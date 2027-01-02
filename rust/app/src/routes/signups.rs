//! `/api/sessions/{id}/signups` — list and add signups for one session.
//!
//! Signups are not a standalone collection; they live inside each session
//! document as a `signups` array in the `sessions` collection. GET returns
//! that array (404 when the session id is unknown); POST appends a signup to
//! the session and persists `sessions`.

use axum::{
    extract::{Path, State},
    http::StatusCode,
    response::IntoResponse,
    routing::get,
    Json, Router,
};
use serde_json::{json, Value};

use crate::store::AppState;

pub fn router() -> Router<AppState> {
    Router::new().route(
        "/sessions/{id}/signups",
        get(list_signups).post(create_signup),
    )
}

/// Find the index of the session whose `id` matches, if any.
fn session_index(sessions: &[Value], id: &str) -> Option<usize> {
    sessions.iter().position(|s| {
        matches!(s.get("id").and_then(|v| v.as_str()), Some(sid) if sid == id)
    })
}

/// `GET /api/sessions/{id}/signups` — return one session's signups array.
async fn list_signups(
    State(state): State<AppState>,
    Path(id): Path<String>,
) -> impl IntoResponse {
    let store = state.db.read().await;
    let sessions = store.sessions();
    let index = sessions
        .as_array()
        .and_then(|arr| session_index(arr, &id));

    match index.and_then(|i| sessions.get(i)) {
        Some(session) => {
            let signups = session
                .get("signups")
                .cloned()
                .unwrap_or_else(|| json!([]));
            (StatusCode::OK, Json(signups)).into_response()
        }
        None => (
            StatusCode::NOT_FOUND,
            Json(json!({ "error": "session not found" })),
        )
            .into_response(),
    }
}

/// `POST /api/sessions/{id}/signups` — append a signup to one session.
async fn create_signup(
    State(state): State<AppState>,
    Path(id): Path<String>,
    Json(body): Json<Value>,
) -> impl IntoResponse {
    let mut store = state.db.write().await;

    let mut created: Option<Value> = None;
    let mut found = false;

    {
        if let Some(sessions) = store.get_mut("sessions") {
            if let Some(arr) = sessions.as_array_mut() {
                if let Some(i) = session_index(arr, &id) {
                    found = true;
                    let session = &mut arr[i];
                    if session.get("signups").is_none() {
                        if let Some(obj) = session.as_object_mut() {
                            obj.insert("signups".to_string(), json!([]));
                        }
                    }
                    if let Some(signups) = session.get_mut("signups") {
                        if let Some(signup_arr) = signups.as_array_mut() {
                            signup_arr.push(body.clone());
                            created = Some(body.clone());
                        }
                    }
                }
            }
        }
    }

    if !found {
        return (
            StatusCode::NOT_FOUND,
            Json(json!({ "error": "session not found" })),
        )
            .into_response();
    }

    match store.save("sessions") {
        Ok(()) => (StatusCode::CREATED, Json(created.unwrap())).into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "error": err.to_string() })),
        )
            .into_response(),
    }
}