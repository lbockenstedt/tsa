use axum::Router;

use crate::store::AppState;

pub mod auth;
pub mod events;
pub mod health;
pub mod sessions;
pub mod signups;

/// Combined `/api` router: health, events, sessions, signups, and auth.
pub fn router() -> Router<AppState> {
    Router::new()
        .merge(health::router())
        .merge(events::router())
        .merge(sessions::router())
        .merge(signups::router())
        .merge(auth::router())
}