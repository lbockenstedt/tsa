//! axum/tower integration tests for the `/api` surface.
//!
//! Each test builds the production router (`tsa_webapp::app`) over an isolated
//! [`JsonStore`] rooted in a fresh temp dir, then drives it with
//! [`tower::ServiceExt::oneshot`] — no listening socket required.

use axum::body::{to_bytes, Body};
use axum::http::{Method, Request, StatusCode};
use serde_json::{json, Value};
use tower::ServiceExt;

use tsa_webapp::app;
use tsa_webapp::store::{AppState, JsonStore};

/// Fresh temp dir (unique per call) so tests never share persisted state.
fn temp_data_dir(tag: &str) -> std::path::PathBuf {
    static COUNTER: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let n = COUNTER.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
    let dir = std::env::temp_dir().join(format!(
        "tsa_it_{}_{}_{}",
        std::process::id(),
        tag,
        n
    ));
    std::fs::create_dir_all(&dir).expect("create temp data dir");
    dir
}

fn test_state(tag: &str) -> AppState {
    AppState::with_store(JsonStore::empty(temp_data_dir(tag)))
}

/// Drive one request through the app and return `(status, json-body)`.
///
/// `oneshot` consumes the router, so a fresh router is built per call from the
/// shared `AppState` (an `Arc<RwLock<JsonStore>>`); store mutations therefore
/// persist across the calls within a test.
async fn call(
    state: &AppState,
    method: Method,
    uri: &str,
    body: Option<Value>,
) -> (StatusCode, Value) {
    let app = app(state.clone());

    let mut builder = Request::builder().method(method).uri(uri);
    let body = match body {
        Some(b) => {
            builder = builder.header("content-type", "application/json");
            Body::from(b.to_string())
        }
        None => Body::empty(),
    };
    let req = builder.body(body).expect("build request");

    let resp = app.oneshot(req).await.expect("oneshot");
    let status = resp.status();
    let bytes = to_bytes(resp.into_body(), usize::MAX)
        .await
        .expect("read response body");
    let value: Value = serde_json::from_slice(&bytes).unwrap_or(Value::Null);
    (status, value)
}

#[tokio::test]
async fn health_returns_ok() {
    let state = test_state("health");
    let (status, body) = call(&state, Method::GET, "/api/health", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body, json!({ "ok": true }));
}

#[tokio::test]
async fn events_list_then_create() {
    let state = test_state("events");

    let (status, body) = call(&state, Method::GET, "/api/events", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body, json!([]));

    let (status, created) = call(
        &state,
        Method::POST,
        "/api/events",
        Some(json!({ "name": "Winter Open" })),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED);
    assert!(created.get("id").is_some(), "event gets an id");

    let (status, body) = call(&state, Method::GET, "/api/events", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body.as_array().map(Vec::len), Some(1));
}

#[tokio::test]
async fn sessions_list_empty() {
    let state = test_state("sessions");
    let (status, body) = call(&state, Method::GET, "/api/sessions", None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body, json!([]));
}

#[tokio::test]
async fn register_then_login() {
    let state = test_state("auth");
    let creds = json!({ "email": "judge@example.com", "password": "secret123" });

    let (status, body) = call(&state, Method::POST, "/api/auth/register", Some(creds.clone())).await;
    assert_eq!(status, StatusCode::CREATED);
    assert_eq!(
        body.get("email").and_then(Value::as_str),
        Some("judge@example.com")
    );
    assert!(body.get("password").is_none(), "password is not echoed");

    let (status, body) = call(&state, Method::POST, "/api/auth/login", Some(creds)).await;
    assert_eq!(status, StatusCode::OK);
    assert!(
        body.get("token").and_then(Value::as_str).is_some(),
        "login issues a token"
    );
}

#[tokio::test]
async fn register_duplicate_email_is_conflict() {
    let state = test_state("auth-dup");
    let creds = json!({ "email": "dup@example.com", "password": "pw" });
    let _ = call(&state, Method::POST, "/api/auth/register", Some(creds.clone())).await;
    let (status, _) = call(&state, Method::POST, "/api/auth/register", Some(creds)).await;
    assert_eq!(status, StatusCode::CONFLICT);
}

#[tokio::test]
async fn login_wrong_password_is_unauthorized() {
    let state = test_state("auth-bad");
    let _ = call(
        &state,
        Method::POST,
        "/api/auth/register",
        Some(json!({ "email": "a@b.c", "password": "right" })),
    )
    .await;
    let (status, _) = call(
        &state,
        Method::POST,
        "/api/auth/login",
        Some(json!({ "email": "a@b.c", "password": "wrong" })),
    )
    .await;
    assert_eq!(status, StatusCode::UNAUTHORIZED);
}

#[tokio::test]
async fn signup_flow_and_unknown_session() {
    let state = test_state("signups");

    let (status, session) = call(
        &state,
        Method::POST,
        "/api/sessions",
        Some(json!({ "name": "Semifinal A" })),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED);
    let sid = session
        .get("id")
        .and_then(Value::as_str)
        .expect("session id")
        .to_string();

    let uri = format!("/api/sessions/{}/signups", sid);
    let (status, _) = call(
        &state,
        Method::POST,
        &uri,
        Some(json!({ "user": "judge@example.com" })),
    )
    .await;
    assert_eq!(status, StatusCode::CREATED);

    let (status, body) = call(&state, Method::GET, &uri, None).await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(body.as_array().map(Vec::len), Some(1));

    let (status, _) = call(&state, Method::GET, "/api/sessions/nope/signups", None).await;
    assert_eq!(status, StatusCode::NOT_FOUND);
}