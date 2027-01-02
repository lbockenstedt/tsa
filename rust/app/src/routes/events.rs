//! `/api/events` — list and create tournament events.
//!
//! Events live in the `events` collection of the [`JsonStore`] (an array of
//! objects). GET returns the array as-is; POST appends a new event (assigning
//! an `id` when the caller omits one) and persists the collection.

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
    Router::new().route("/events", get(list_events).post(create_event))
}

/// `GET /api/events` — return the full events collection.
async fn list_events(State(state): State<AppState>) -> Json<Value> {
    let store = state.db.read().await;
    Json(store.events().clone())
}

/// `POST /api/events` — append an event to the collection and persist it.
async fn create_event(
    State(state): State<AppState>,
    Json(body): Json<Value>,
) -> impl IntoResponse {
    let mut store = state.db.write().await;

    let mut event = body;
    if event.get("id").is_none() {
        event["id"] = json!(Uuid::new_v4().to_string());
    }
    let created = event.clone();

    {
        let events = store
            .get_mut("events")
            .expect("events collection is always present");
        if let Some(arr) = events.as_array_mut() {
            arr.push(event);
        }
    }

    match store.save("events") {
        Ok(()) => (StatusCode::CREATED, Json(created)).into_response(),
        Err(err) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({ "error": err.to_string() })),
        )
            .into_response(),
    }
}