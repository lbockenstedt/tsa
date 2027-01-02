//! JSON-file-backed data store.
//!
//! [`JsonStore`] persists the five TSA collections as plain JSON documents —
//! `users.json`, `states.json`, `events.json`, `sessions.json`, and
//! `email_templates.json` — under `TSA_DATA_DIR` (default `../data`).
//!
//! Every collection is held as an untyped [`serde_json::Value`], so the store
//! round-trips whatever documents the Python `store.py` produces without
//! imposing a schema: reads parse the file as-is, and writes serialize the
//! value back as-is. Persistence mirrors the Python store's `_write_json`
//! (2-space indent, sorted keys, temp-file + fsync + atomic rename, 0600
//! permissions), so files written here stay interchangeable with the Python
//! side.

use serde_json::{json, Value};
use std::fs;
use std::io::{self, ErrorKind, Write};
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tokio::sync::RwLock;

/// Collections persisted as `<data_dir>/<name>.json`.
pub const COLLECTIONS: [&str; 5] = [
    "users",
    "states",
    "events",
    "sessions",
    "email_templates",
];

/// Default document for `email_templates.json` when the file is absent,
/// matching the Python store's default.
fn default_email_templates() -> Value {
    json!({ "global": {}, "states": {}, "systemTemplates": {} })
}

/// Application state shared across handlers.
#[derive(Clone, Debug)]
pub struct AppState {
    pub db: Arc<RwLock<JsonStore>>,
}

impl AppState {
    /// Build the state by loading [`JsonStore`] from `TSA_DATA_DIR`.
    ///
    /// Panics if the data directory cannot be read or a collection file is
    /// malformed — failing fast at startup rather than running against a
    /// silently emptied store.
    pub fn new() -> Self {
        let db = JsonStore::load().expect("failed to load JSON data store");
        Self::with_store(db)
    }

    /// Wrap an already-loaded store (useful for tests).
    pub fn with_store(store: JsonStore) -> Self {
        Self {
            db: Arc::new(RwLock::new(store)),
        }
    }
}

/// JSON-file-backed store for the five TSA collections.
#[derive(Debug)]
pub struct JsonStore {
    data_dir: PathBuf,
    users: Value,
    states: Value,
    events: Value,
    sessions: Value,
    email_templates: Value,
}

impl JsonStore {
    /// Data directory from `TSA_DATA_DIR`, defaulting to `../data`.
    pub fn resolve_data_dir() -> PathBuf {
        std::env::var("TSA_DATA_DIR")
            .map(PathBuf::from)
            .unwrap_or_else(|_| PathBuf::from("../data"))
    }

    /// Load all five collections from disk.
    ///
    /// Creates the data directory if needed. A missing collection file falls
    /// back to its empty default (users/states/events/sessions start as an
    /// empty array; email_templates gets the Python store's default shape);
    /// unreadable or malformed files are propagated as errors. Files are
    /// only created on disk once a collection is saved.
    pub fn load() -> io::Result<Self> {
        let data_dir = Self::resolve_data_dir();
        fs::create_dir_all(&data_dir)?;
        Ok(Self {
            data_dir: data_dir.clone(),
            users: Self::read_collection(&data_dir, "users", json!([]))?,
            states: Self::read_collection(&data_dir, "states", json!([]))?,
            events: Self::read_collection(&data_dir, "events", json!([]))?,
            sessions: Self::read_collection(&data_dir, "sessions", json!([]))?,
            email_templates: Self::read_collection(
                &data_dir,
                "email_templates",
                default_email_templates(),
            )?,
        })
    }

    /// Build an empty store rooted at `data_dir` without reading disk.
    ///
    /// Collections start at their empty defaults (the same fallbacks
    /// [`JsonStore::load`] uses for missing files). [`JsonStore::save`] writes
    /// to `data_dir`, so callers that persist should ensure the directory
    /// exists. Intended for tests that need an isolated store.
    pub fn empty(data_dir: PathBuf) -> Self {
        Self {
            data_dir,
            users: json!([]),
            states: json!([]),
            events: json!([]),
            sessions: json!([]),
            email_templates: default_email_templates(),
        }
    }

    /// Data directory the collections are read from and written to.
    pub fn data_dir(&self) -> &Path {
        &self.data_dir
    }

    /// Borrow one collection by name (see [`COLLECTIONS`]).
    pub fn get(&self, name: &str) -> Option<&Value> {
        match name {
            "users" => Some(&self.users),
            "states" => Some(&self.states),
            "events" => Some(&self.events),
            "sessions" => Some(&self.sessions),
            "email_templates" => Some(&self.email_templates),
            _ => None,
        }
    }

    /// Mutably borrow one collection by name (see [`COLLECTIONS`]).
    pub fn get_mut(&mut self, name: &str) -> Option<&mut Value> {
        match name {
            "users" => Some(&mut self.users),
            "states" => Some(&mut self.states),
            "events" => Some(&mut self.events),
            "sessions" => Some(&mut self.sessions),
            "email_templates" => Some(&mut self.email_templates),
            _ => None,
        }
    }

    /// Current `users.json` document.
    pub fn users(&self) -> &Value {
        &self.users
    }

    /// Current `states.json` document.
    pub fn states(&self) -> &Value {
        &self.states
    }

    /// Current `events.json` document.
    pub fn events(&self) -> &Value {
        &self.events
    }

    /// Current `sessions.json` document.
    pub fn sessions(&self) -> &Value {
        &self.sessions
    }

    /// Current `email_templates.json` document.
    pub fn email_templates(&self) -> &Value {
        &self.email_templates
    }

    /// Persist one collection to `<data_dir>/<name>.json`.
    pub fn save(&self, name: &str) -> io::Result<()> {
        let value = self.get(name).ok_or_else(|| {
            io::Error::new(
                ErrorKind::InvalidInput,
                format!("unknown collection: {name}"),
            )
        })?;
        let path = self.data_dir.join(format!("{name}.json"));
        write_json_atomic(&path, value)
    }

    /// Persist all five collections.
    pub fn save_all(&self) -> io::Result<()> {
        for name in COLLECTIONS {
            self.save(name)?;
        }
        Ok(())
    }

    fn read_collection(data_dir: &Path, name: &str, default: Value) -> io::Result<Value> {
        let path = data_dir.join(format!("{name}.json"));
        match fs::read(&path) {
            Ok(raw) => serde_json::from_slice(&raw).map_err(|err| {
                io::Error::new(
                    ErrorKind::InvalidData,
                    format!("{}: {err}", path.display()),
                )
            }),
            Err(err) if err.kind() == ErrorKind::NotFound => Ok(default),
            Err(err) => Err(err),
        }
    }
}

/// Serialize `value` to `path` the way the Python store's `_write_json` does:
/// pretty JSON (2-space indent; serde_json's default map sorts keys, matching
/// `sort_keys=True`), written to a temp file, fsynced, then atomically renamed
/// into place with 0600 permissions.
fn write_json_atomic(path: &Path, value: &Value) -> io::Result<()> {
    let body =
        serde_json::to_string_pretty(value).map_err(|err| io::Error::new(ErrorKind::InvalidData, err))?;
    let tmp = path.with_extension("tmp");
    let mut file = fs::File::create(&tmp)?;
    file.write_all(body.as_bytes())?;
    file.sync_all()?;
    drop(file);
    fs::rename(&tmp, path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o600))?;
    }
    Ok(())
}