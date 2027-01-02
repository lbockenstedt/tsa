//! `/api/auth/*` — self-registration and login.
//!
//! Users live in the `users` collection of the [`JsonStore`] (an array of
//! objects). `POST /register` creates a user (409 on a duplicate email);
//! `POST /login` verifies the email/password pair and returns a bearer token
//! (401 on a mismatch).
//!
//! NOTE: passwords are persisted as supplied. The production Python service
//! hashes them into CloudVault; wiring a hash crate here is a follow-up and is
//! intentionally out of scope for this routing pass. The `password` field is
//! stripped from every response.

use axum::{
    extract::State,
    http::StatusCode,
    response::IntoResponse,
    routing::post,
    Json, Router,
};
use serde_json::{json, Value};
use uuid::Uuid;

use crate::store::AppState;

pub fn router() -> Router<AppState> {
    Router::new().route("/auth/register", post(register)).route("/auth/login", post(login))
}

/// Pull `email` and `password` out of a request body.
fn credentials(body: &Value) -> Option<(String, String)> {
    let email = body.get("email").and_then(|v| v.as_str())?;
    let password = body.get("password").and_then(|v| v.as_str())?;
    Some((email.to_string(), password.to_string()))
}

/// `POST /api/auth/register` — create a user.
async fn register(
    State(state): State<AppState>,
    Json(body): Json<Value>,
) -> impl IntoResponse {
    let (email, password) = match credentials(&body) {
        Some(pair) => pair,
        None => {
            return (
                StatusCode::BAD_REQUEST,
                Json(json!({ "error": "email and password are required" })),
            )
                .into_response()
        }
    };

    let mut store = state.db.write().await;

    let duplicate = store
        .users()
        .as_array()
        .map_or(false, |users| {
            users.iter().any(|u| {
                matches!(
                    u.get("email").and_then(|v| v.as_str()),
                    Some(e) if e == email.as_str()
                )
            })
        });
    if duplicate {
        return (
            StatusCode::CONFLICT,
            Json(json!({ "error": "email already registered" })),
        )
            .into_response();
    }

    let mut user = body;
    if user.get("id").is_none() {
        user["id"] = json!(Uuid::new_v4().to_string());
    }
    user["email"] = json!(email);
    user["password"] = json!(password);

    let mut public = user.clone();
    if let Some(obj) = public.as_object_mut() {
        obj.remove("password");
    }

    {
        let users = store.get_mut("users").expect("users collection is always present");
        if let Some(arr) = users.as_array_mut() {
            arr.push(user);
        }
    }

    match store.save("users") {
        Ok(()) => (StatusCode::CREATED, Json(public)).into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "error": err.to_string() })),
        )
            .into_response(),
    }
}

/// `POST /api/auth/login` — verify credentials and issue a token.
async fn login(
    State(state): State<AppState>,
    Json(body): Json<Value>,
) -> impl IntoResponse {
    let (email, password) = match credentials(&body) {
        Some(pair) => pair,
        None => {
            return (
                StatusCode::BAD_REQUEST,
                Json(json!({ "error": "email and password are required" })),
            )
                .into_response()
        }
    };

    let store = state.db.read().await;
    let user = store.users().as_array().and_then(|users| {
        users.iter().find(|u| {
            matches!(
                u.get("email").and_then(|v| v.as_str()),
                Some(e) if e == email.as_str()
            )
        })
    });

    let valid = match user {
        Some(u) => matches!(
            u.get("password").and_then(|v| v.as_str()),
            Some(p) if p == password.as_str()
        ),
        None => false,
    };

    if valid {
        (
            StatusCode::OK,
            Json(json!({ "token": Uuid::new_v4().to_string(), "email": email })),
        )
            .into_response()
    } else {
        (
            StatusCode::UNAUTHORIZED,
            Json(json!({ "error": "invalid credentials" })),
        )
            .into_response()
    }
}