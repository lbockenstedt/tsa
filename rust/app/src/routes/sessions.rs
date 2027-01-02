//! `/api/sessions` — list and create tournament sessions.
//!
//! Sessions live in the `sessions` collection of the [`JsonStore`] (an array
//! of objects). Each session may carry a `signups` array (managed by the
//! signups routes). GET returns the array as-is; POST appends a new session
//! (assigning an `id` when omitted, seeding an empty `signups` array) and
//! persists the collection.

use axum::{
    extract::State,
    http::StatusCode,
    response::IntoResponse,
    routing::get,
    Json, Router,
};
use serde_json::{json, Value};
use uuid::Uuid;

use crate::store::AppState;

pub fn router() -> Router<AppState> {
    Router::new().route("/sessions", get(list_sessions).post(create_session))
}

/// `GET /api/sessions` — return the full sessions collection.
async fn list_sessions(State(state): State<AppState>) -> Json<Value> {
    let store = state.db.read().await;
    Json(store.sessions().clone())
}

/// `POST /api/sessions` — append a session to the collection and persist it.
async fn create_session(
    State(state): State<AppState>,
    Json(body): Json<Value>,
) -> impl IntoResponse {
    let mut store = state.db.write().await;

    let mut session = body;
    if session.get("id").is_none() {
        session["id"] = json!(Uuid::new_v4().to_string());
    }
    if session.get("signups").is_none() {
        session["signups"] = json!([]);
    }
    let created = session.clone();

    {
        let sessions = store
            .get_mut("sessions")
            .expect("sessions collection is always present");
        if let Some(arr) = sessions.as_array_mut() {
            arr.push(session);
        }
    }

    match store.save("sessions") {
        Ok(()) => (StatusCode::CREATED, Json(created)).into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "error": err.to_string() })),
        )
            .into_response(),
    }
}