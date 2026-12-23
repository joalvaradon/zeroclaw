//! The channel trim breadcrumb stays its own front row, and the recorded
//! breadcrumb flag follows that row: a cap eviction keeps the breadcrumb, the
//! next user row is never merged into it, and a flag that no longer matches
//! the front row is lowered instead of pinning a real message.

use super::super::*;
use super::*;
use zeroclaw_infra::session_backend::SessionBackend;

/// Records every request and answers with plain text.
#[derive(Default)]
struct RecordingProvider {
    requests: std::sync::Mutex<Vec<Vec<ChatMessage>>>,
}

#[async_trait::async_trait]
impl ModelProvider for RecordingProvider {
    async fn chat_with_system(
        &self,
        _system_prompt: Option<&str>,
        _message: &str,
        _model: &str,
        _temperature: Option<f64>,
    ) -> anyhow::Result<String> {
        Ok("ok".to_string())
    }

    async fn chat_with_history(
        &self,
        messages: &[ChatMessage],
        _model: &str,
        _temperature: Option<f64>,
    ) -> anyhow::Result<String> {
        self.requests
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .push(messages.to_vec());
        Ok("Answer: ok".to_string())
    }
}

impl ::zeroclaw_api::attribution::Attributable for RecordingProvider {
    fn role(&self) -> ::zeroclaw_api::attribution::Role {
        ::zeroclaw_api::attribution::Role::Provider(
            ::zeroclaw_api::attribution::ProviderKind::Model(
                ::zeroclaw_api::attribution::ModelProviderKind::Custom,
            ),
        )
    }
    fn alias(&self) -> &str {
        "RecordingProvider"
    }
}

fn user_message(id: &str, content: &str) -> zeroclaw_api::channel::ChannelMessage {
    zeroclaw_api::channel::ChannelMessage {
        id: id.to_string(),
        sender: "alice".to_string(),
        reply_target: "chat-breadcrumb".to_string(),
        content: content.to_string(),
        channel: "test-channel".into(),
        channel_alias: None,
        timestamp: 1,
        thread_ts: None,
        interruption_scope_id: None,
        attachments: vec![],
        subject: None,
        ..Default::default()
    }
}

/// Runs one channel turn against a seeded transcript and a context budget
/// that cannot hold the oldest turn; returns the request the model got and
/// the stored transcript afterwards.
async fn run_turn_over_seeded_transcript(
    seed: Vec<ChatMessage>,
    content: &str,
) -> (Vec<ChatMessage>, Vec<ChatMessage>) {
    let tmp = tempfile::TempDir::new().unwrap();
    let backend = Arc::new(SqliteSessionBackend::new(tmp.path()).unwrap());
    let key = conversation_history_key(&user_message("m0", ""));
    for row in seed {
        backend.append(&key, &row).unwrap();
    }
    backend.set_session_trim_breadcrumb(&key, true).unwrap();

    let channel_impl = Arc::new(RecordingChannel::default());
    let provider = Arc::new(RecordingProvider::default());
    let ctx = test_channel_ctx_with_backend_channel_and_provider(
        Arc::clone(&backend) as Arc<dyn SessionBackend>,
        channel_impl,
        Arc::clone(&provider) as Arc<dyn ModelProvider>,
        5000,
    );
    process_channel_message(ctx, user_message("m3", content), CancellationToken::new()).await;

    let sent = provider
        .requests
        .lock()
        .unwrap()
        .last()
        .cloned()
        .expect("the turn reaches the model");
    (sent, backend.load(&key))
}

/// The recorded flag says a breadcrumb leads the transcript, but the front
/// row is an old real user message (the breadcrumb itself was evicted). The
/// next trim must drop that old message instead of pinning it and dropping
/// the recent turns.
#[test]
fn a_stale_breadcrumb_flag_does_not_pin_an_old_message_over_recent_turns() {
    run_channel_dispatch_test(|| async {
        let old_question = format!("OLD unrelated question. {}", "padding ".repeat(4000));
        let (sent, stored) = run_turn_over_seeded_transcript(
            vec![
                ChatMessage::user(&old_question),
                ChatMessage::assistant("old unrelated answer"),
                ChatMessage::user("RECENT question"),
                ChatMessage::assistant("recent answer"),
            ],
            "follow-up question",
        )
        .await;

        assert!(
            sent.iter().any(|m| m.content.contains("RECENT question")),
            "the recent turn must survive the trim: {sent:?}"
        );
        assert!(
            sent.iter()
                .all(|m| !m.content.contains("OLD unrelated question")),
            "the old message must be trimmed, not pinned as a breadcrumb: {sent:?}"
        );
        assert!(
            stored
                .iter()
                .all(|m| !m.content.contains("OLD unrelated question")),
            "the persisted transcript follows the trim: {stored:?}"
        );
        assert!(
            stored.iter().any(|m| m.content.contains("RECENT question")),
            "the recent turn stays persisted: {stored:?}"
        );
    });
}

/// After a trim the transcript leads with the breadcrumb row. The next turn
/// must not merge the first retained user turn into it, which would pin that
/// turn under the breadcrumb flag.
#[test]
fn the_breadcrumb_row_never_absorbs_the_turn_after_it() {
    run_channel_dispatch_test(|| async {
        let crumb = zeroclaw_runtime::agent::history_trim::breadcrumb();
        let (sent, stored) = run_turn_over_seeded_transcript(
            vec![
                crumb.clone(),
                ChatMessage::user(format!("FIRST kept turn {}", "pad ".repeat(6000))),
                ChatMessage::assistant("first answer"),
                ChatMessage::user("SECOND kept turn"),
                ChatMessage::assistant("second answer"),
            ],
            "third question",
        )
        .await;

        assert!(
            sent.iter().all(|m| !m.content.contains("FIRST kept turn")),
            "the oldest turn after the breadcrumb is the one trimmed: {sent:?}"
        );
        assert!(
            sent.iter().any(|m| m.content.contains("SECOND kept turn")),
            "newer turns survive: {sent:?}"
        );
        assert!(
            sent.iter().any(|m| m.content == crumb.content),
            "the breadcrumb stays its own row: {sent:?}"
        );
        assert_eq!(stored[0].content, crumb.content, "{stored:?}");
        assert!(
            stored
                .iter()
                .all(|m| !m.content.contains("FIRST kept turn")),
            "{stored:?}"
        );
    });
}

#[test]
fn normalization_keeps_the_breadcrumb_row_apart_from_the_next_user_row() {
    let crumb = zeroclaw_runtime::agent::history_trim::breadcrumb();
    let turns = vec![
        crumb.clone(),
        ChatMessage::user("first kept turn"),
        ChatMessage::assistant("answer"),
        ChatMessage::user("one"),
        ChatMessage::user("two"),
    ];
    let normalized = normalize_cached_channel_turns(turns);
    assert_eq!(normalized[0].content, crumb.content);
    assert_eq!(normalized[1].content, "first kept turn");
    assert_eq!(
        normalized.len(),
        4,
        "other consecutive user rows still merge"
    );
    assert_eq!(normalized[3].content, "one\n\ntwo");
}

#[test]
fn cache_cap_eviction_keeps_the_breadcrumb_in_front() {
    let crumb = zeroclaw_runtime::agent::history_trim::breadcrumb();
    let mut turns = vec![crumb.clone()];
    for i in 0..6 {
        turns.push(ChatMessage::user(format!("u{i}")));
        turns.push(ChatMessage::assistant(format!("a{i}")));
    }
    let mut with_flag = turns.clone();
    evict_cached_turns_to_cap(&mut with_flag, 5, true);
    assert_eq!(with_flag.len(), 5);
    assert_eq!(with_flag[0].content, crumb.content);
    assert_eq!(with_flag[4].content, "a5");

    let mut without_flag = turns;
    evict_cached_turns_to_cap(&mut without_flag, 5, false);
    assert_eq!(without_flag.len(), 5);
    assert_eq!(without_flag[4].content, "a5");
    assert_ne!(without_flag[0].content, crumb.content);
}

/// Appends through a second handle while the real backend is deciding what
/// hydration should write, the way a session tool in another component does.
struct AppendsDuringReconcile {
    inner: std::sync::Arc<dyn SessionBackend>,
    writer: std::sync::Arc<dyn SessionBackend>,
}

impl SessionBackend for AppendsDuringReconcile {
    fn load(&self, key: &str) -> Vec<ChatMessage> {
        self.inner.load(key)
    }
    fn append(&self, key: &str, message: &ChatMessage) -> std::io::Result<()> {
        self.inner.append(key, message)
    }
    fn remove_last(&self, key: &str) -> std::io::Result<bool> {
        self.inner.remove_last(key)
    }
    fn list_sessions(&self) -> Vec<String> {
        self.inner.list_sessions()
    }
    fn reconcile_conversation_state(
        &self,
        key: &str,
        decide: &mut zeroclaw_infra::session_backend::ConversationDecision<'_>,
    ) -> std::io::Result<()> {
        let (mut calls, mut pending) = (0, None);
        self.inner
            .reconcile_conversation_state(key, &mut |messages, flag| {
                // The second call is the one made under the backend's guard.
                calls += 1;
                if calls == 2 {
                    let writer = self.writer.clone();
                    let key = key.to_string();
                    let (started, running) = std::sync::mpsc::channel();
                    pending = Some(std::thread::spawn(move || {
                        started.send(()).unwrap();
                        writer
                            .append(&key, &ChatMessage::user("appended meanwhile"))
                            .unwrap();
                    }));
                    running.recv().unwrap();
                    std::thread::sleep(std::time::Duration::from_millis(300));
                }
                decide(messages, flag)
            })?;
        pending
            .expect("hydration must reach the decision")
            .join()
            .unwrap();
        Ok(())
    }
}

fn assert_hydration_keeps_a_concurrent_append(
    inner: std::sync::Arc<dyn SessionBackend>,
    writer: std::sync::Arc<dyn SessionBackend>,
    rows: usize,
) {
    let key = "concurrent";
    for i in 0..rows {
        let message = if i % 2 == 0 {
            ChatMessage::user(format!("turn {i}"))
        } else {
            ChatMessage::assistant(format!("reply {i}"))
        };
        inner.append(key, &message).unwrap();
    }
    let backend = AppendsDuringReconcile {
        inner: inner.clone(),
        writer,
    };

    let hydrated = hydrate_session_transcript(&backend, key)
        .expect("reconciliation must succeed")
        .expect("session must hydrate");

    let mut expected: Vec<(String, String)> = hydrated
        .messages
        .iter()
        .map(|m| (m.role.clone(), m.content.clone()))
        .collect();
    expected.push(("user".into(), "appended meanwhile".into()));
    let stored: Vec<(String, String)> = inner
        .load(key)
        .into_iter()
        .map(|m| (m.role, m.content))
        .collect();
    assert_eq!(stored, expected);
}

/// One row count over the cap that ends in an assistant row, one over it that
/// ends in an unanswered user row, and one unanswered row under the cap.
const CONCURRENT_APPEND_ROWS: [usize; 3] = [MAX_CHANNEL_HISTORY + 2, MAX_CHANNEL_HISTORY + 1, 3];

#[test]
fn hydration_keeps_a_concurrent_append_jsonl() {
    for rows in CONCURRENT_APPEND_ROWS {
        let tmp = tempfile::TempDir::new().unwrap();
        let open = || -> std::sync::Arc<dyn SessionBackend> {
            std::sync::Arc::new(
                zeroclaw_infra::session_store::SessionStore::new(tmp.path()).unwrap(),
            )
        };
        assert_hydration_keeps_a_concurrent_append(open(), open(), rows);
    }
}

#[test]
fn hydration_keeps_a_concurrent_append_sqlite() {
    for rows in CONCURRENT_APPEND_ROWS {
        let tmp = tempfile::TempDir::new().unwrap();
        let open = || -> std::sync::Arc<dyn SessionBackend> {
            std::sync::Arc::new(
                zeroclaw_infra::session_sqlite::SqliteSessionBackend::new(tmp.path()).unwrap(),
            )
        };
        assert_hydration_keeps_a_concurrent_append(open(), open(), rows);
    }
}

fn stored_texts(backend: &dyn SessionBackend, key: &str) -> Vec<String> {
    backend.load(key).into_iter().map(|m| m.content).collect()
}

fn texts(messages: &[ChatMessage]) -> Vec<&str> {
    messages.iter().map(|m| m.content.as_str()).collect()
}

/// A channel context over a real store, plus a second handle that writes to
/// it the way `sessions_send` does.
fn ctx_with_second_writer(
    tmp: &std::path::Path,
) -> (
    Arc<ChannelRuntimeContext>,
    Arc<SqliteSessionBackend>,
    SqliteSessionBackend,
) {
    let backend = Arc::new(SqliteSessionBackend::new(tmp).unwrap());
    let ctx = test_channel_ctx_with_backend_channel_and_provider(
        Arc::clone(&backend) as Arc<dyn SessionBackend>,
        Arc::new(RecordingChannel::default()),
        Arc::new(RecordingProvider::default()) as Arc<dyn ModelProvider>,
        50_000,
    );
    (ctx, backend, SqliteSessionBackend::new(tmp).unwrap())
}

/// `sent_during_turn` chooses whether the other writer's message lands after
/// the turn's inbound message or before it.
fn assert_trim_keeps_another_writers_message(sent_during_turn: bool) {
    let tmp = tempfile::TempDir::new().unwrap();
    let (ctx, backend, other) = ctx_with_second_writer(tmp.path());
    let key = "trim";
    append_sender_turn(&ctx, key, ChatMessage::user("first question")).unwrap();
    append_sender_turn(&ctx, key, ChatMessage::assistant("first answer")).unwrap();
    let send = || {
        other
            .append(key, &ChatMessage::user("sent by another agent"))
            .unwrap()
    };
    if !sent_during_turn {
        send();
    }
    let known = append_sender_turn(&ctx, key, ChatMessage::user("second question")).unwrap();
    if sent_during_turn {
        send();
    }

    // The trim drops the first turn from what the loop saw.
    let trimmed = known[2..].to_vec();
    assert!(resync_sender_history_after_trim(
        &ctx, key, &trimmed, false, &known, false
    ));

    let stored = stored_texts(backend.as_ref(), key);
    assert!(
        stored.iter().any(|text| text == "sent by another agent"),
        "the trim dropped another writer's message: {stored:?}"
    );
    assert!(!stored.iter().any(|text| text == "first question"));
    let cached = ctx
        .conversation_histories
        .lock()
        .unwrap()
        .peek(key)
        .cloned()
        .unwrap();
    assert_eq!(texts(&cached), stored);
}

#[test]
fn trim_keeps_a_message_sent_between_turns() {
    assert_trim_keeps_another_writers_message(false);
}

#[test]
fn trim_keeps_a_message_sent_during_the_turn() {
    assert_trim_keeps_another_writers_message(true);
}

#[test]
fn rollback_removes_the_orphan_turn_and_not_a_later_message() {
    let tmp = tempfile::TempDir::new().unwrap();
    let (ctx, backend, other) = ctx_with_second_writer(tmp.path());
    let key = "rollback";
    append_sender_turn(&ctx, key, ChatMessage::user("failed question")).unwrap();
    other
        .append(key, &ChatMessage::user("sent by another agent"))
        .unwrap();

    assert!(rollback_orphan_user_turn(&ctx, key, "failed question"));

    assert_eq!(
        stored_texts(backend.as_ref(), key),
        ["sent by another agent"]
    );
    let cached = ctx
        .conversation_histories
        .lock()
        .unwrap()
        .peek(key)
        .cloned()
        .unwrap();
    assert_eq!(texts(&cached), ["sent by another agent"]);
}
