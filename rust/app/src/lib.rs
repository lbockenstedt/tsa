//! TSA web application library.
//!
//! Exposes the data [`store`], the `auth` middleware, and the HTTP
//! [`routes`], plus [`app`] which assembles the production router (API nested
//! under `/api` with a static WebUI fallback). Integration tests build the
//! same router against an isolated [`store::JsonStore`].

pub mod auth;
pub mod routes;
pub mod store;

use axum::Router;
use tower_http::{services::ServeDir, trace::TraceLayer};

use crate::store::AppState;

/// Assemble the full application router: the API nested under `/api`, a static
/// WebUI fallback, request tracing, and the shared [`AppState`].
pub fn app(state: AppState) -> Router {
    let webui_dir =
        std::env::var("TSA_WEBUI_DIR").unwrap_or_else(|_| "../webui".to_string());

    Router::new()
        .nest("/api", routes::router())
        .fallback_service(ServeDir::new(webui_dir))
        .with_state(state)
        .layer(TraceLayer::new_for_http())
}