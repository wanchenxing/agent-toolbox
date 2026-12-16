import importlib.machinery
import importlib.util
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

BIN_DIR = Path(__file__).resolve().parent.parent / "bin"
SESS_BIN = BIN_DIR / "sess"


def load_script(name: str, path: Path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


sess = load_script("sess_mod", SESS_BIN)


class TestSessUnit(unittest.TestCase):
    def test_user_said_strips_system_reminders_and_keeps_slash_args(self):
        blocks = [
            {"type": "text", "text": "<system-reminder>internal context</system-reminder>"},
            {"type": "text", "text": "<command-name>/plan</command-name><command-args>refactor parser</command-args>"},
            {"type": "text", "text": "<system-reminder>noise</system-reminder>\n实际提问内容"},
            {"type": "text", "text": "This session is being continued from a previous conversation."},
        ]
        got = sess.user_said(blocks)
        self.assertIn("/plan refactor parser", got)
        self.assertIn("实际提问内容", got)
        self.assertNotIn("internal context", got)
        self.assertNotIn("This session is being continued", got)

    def test_codex_user_extracts_reply_and_request_section(self):
        reply = '<send_user_message_question_reply>[{"question":"Port?","answer":"8080"}]</send_user_message_question_reply>'
        self.assertEqual(sess.codex_user(reply), "（回答提问“Port?”）8080")

        wrapped = "<environment_context>macOS</environment_context>\n## My request for Codex:\nFix the flaky test"
        self.assertEqual(sess.codex_user(wrapped), "Fix the flaky test")

        self.assertEqual(sess.codex_user("# AGENTS.md\nrules here"), "")


class TestSessCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="test_sess_")
        self.root = Path(self.tmp.name)
        self.claude_root = self.root / "claude"
        self.anti_root = self.root / "anti"
        self.codex_root = self.root / "codex"
        self.codex_cache = self.root / "cache #1" / "codex.sqlite3"
        self.env = {
            **os.environ,
            "SESS_CLAUDE_ROOT": str(self.claude_root),
            "SESS_ANTI_ROOT": str(self.anti_root),
            "SESS_CODEX_ROOT": str(self.codex_root),
            "SESS_CODEX_CACHE": str(self.codex_cache),
        }

    def tearDown(self):
        self.tmp.cleanup()

    def run_sess(self, *args, check=True):
        return subprocess.run(
            [sys.executable, str(SESS_BIN), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=check,
        )

    def _run_jump(self, output, sid):
        line = next(line for line in output.splitlines() if f"看前后文：sess show {sid} " in line)
        cmd = shlex.split(line.partition("看前后文：")[2].removesuffix("）"))
        result = self.run_sess(*cmd[1:], check=False)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return result.stdout

    def _write_jsonl(self, path: Path, items: list[dict], mtime: float | None = None):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in items) + "\n",
            encoding="utf-8",
        )
        if mtime is not None:
            os.utime(path, (mtime, mtime))

    def test_claude_list_grep_fork_dedup_and_show(self):
        now = time.time()
        ts1 = "2026-12-10T10:00:00Z"
        ts2 = "2026-12-10T10:01:00Z"
        ts3 = "2026-12-10T10:02:00Z"

        shared = [
            {"type": "custom-title", "customTitle": "Auth Refactor"},
            {
                "type": "attachment",
                "timestamp": ts1,
                "cwd": "/tmp/demo",
                "attachment": {"type": "queued_command", "origin": {"kind": "human"}, "prompt": "检查 token 刷新逻辑"},
            },
            {
                "type": "user",
                "timestamp": ts1,
                "cwd": "/tmp/demo",
                "origin": {"kind": "human"},
                "message": {"content": [{"type": "text", "text": "<system-reminder>ignore</system-reminder>检查 token 刷新逻辑"}]},
            },
            {
                "type": "assistant",
                "timestamp": ts2,
                "cwd": "/tmp/demo",
                "message": {
                    "content": [
                        {"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "pytest tests/auth_test.py"}},
                        {"type": "text", "text": "已定位 refresh_token 竞态问题，建议加互斥锁。"},
                    ]
                },
            },
            {
                "type": "user",
                "timestamp": ts2,
                "cwd": "/tmp/demo",
                "origin": {"kind": "human"},
                "message": {"content": [{"type": "tool_result", "tool_use_id": "tu1", "content": "3 passed in 0.4s"}]},
            },
        ]

        proj = self.claude_root / "demo-proj"
        # Original session + newer forked session sharing identical history
        self._write_jsonl(proj / "aaaa1111-0000-0000-0000-000000000001.jsonl", shared, mtime=now - 100)
        self._write_jsonl(
            proj / "bbbb2222-0000-0000-0000-000000000002.jsonl",
            shared + [
                {"type": "custom-title", "customTitle": "Auth Refactor (Fork)"},
                {"type": "assistant", "timestamp": ts3, "cwd": "/tmp/demo", "message": {"content": [{"type": "text", "text": "补充了单元测试。"}]}},
            ],
            mtime=now - 10,
        )

        # list should show deduplicated user count = 1 (queued_command duplicate collapsed)
        r_list = self.run_sess("list", "-a")
        self.assertIn("Auth Refactor", r_list.stdout)
        self.assertIn("用户说了 1 次", r_list.stdout)

        # grep should fold the forked duplicate instead of expanding twice
        r_grep = self.run_sess("grep", "refresh_token", "-a")
        self.assertIn("bbbb2222", r_grep.stdout)
        self.assertIn("分叉会话", r_grep.stdout)
        self.assertIn("sess show bbbb2222 -g refresh_token", r_grep.stdout)

        # show with -g and --tools should surface command output and highlight match
        r_show = self.run_sess("show", "bbbb2222", "--tools", "-g", "pytest")
        self.assertIn("⟦pytest⟧", r_show.stdout)
        self.assertIn("3 passed", r_show.stdout)

    def test_grep_multiple_terms_match_across_messages(self):
        now = time.time()

        def session(title, *texts):
            items = [{"type": "custom-title", "customTitle": title}]
            for i, t in enumerate(texts):
                ts = f"2026-12-10T10:0{i}:00Z"
                if i % 2 == 0:
                    items.append({"type": "user", "timestamp": ts, "origin": {"kind": "human"}, "message": {"content": t}})
                else:
                    items.append({"type": "assistant", "timestamp": ts, "message": {"content": [{"type": "text", "text": t}]}})
            return items

        proj = self.claude_root / "thesis"
        self._write_jsonl(proj / "cccc3333-0000-0000-0000-000000000003.jsonl",
                          session("Spread", "开题报告怎么写", "先定选题", "中期检查要交什么"), mtime=now - 30)
        self._write_jsonl(proj / "dddd4444-0000-0000-0000-000000000004.jsonl",
                          session("Together", "开题和中期的时间表"), mtime=now - 20)
        self._write_jsonl(proj / "eeee5555-0000-0000-0000-000000000005.jsonl",
                          session("OnlyOne", "开题报告的格式"), mtime=now - 10)

        r = self.run_sess("grep", "开题", "中期", "-a")
        self.assertIn("Spread  共 2 处，0 处几个词在同一条里", r.stdout)
        self.assertIn("Together  共 1 处，1 处几个词在同一条里", r.stdout)
        self.assertIn("[用户 · 开题+中期]", r.stdout)
        self.assertNotIn("OnlyOne", r.stdout)
        self.assertIn("2 场有命中；另有 1 场只搜到其中一部分词", r.stdout)
        spread = self._run_jump(r.stdout, "cccc3333")
        self.assertEqual(spread.count(" · 命中"), 2)
        self.assertIn("⟦开题⟧报告怎么写", spread)
        self.assertIn("⟦中期⟧检查要交什么", spread)
        together = self._run_jump(r.stdout, "dddd4444")
        self.assertEqual(together.count(" · 命中"), 1)
        self.assertIn("⟦开题⟧和⟦中期⟧的时间表", together)

        # 几个词写进一对引号时按一整串找；没搜到要提示分开写
        r_phrase = self.run_sess("grep", "开题 中期", "-a", check=False)
        self.assertEqual(r_phrase.returncode, 1)
        self.assertIn("分开写", r_phrase.stdout)

    def test_grep_jump_keeps_regexes_independent(self):
        self._write_jsonl(
            self.claude_root / "demo" / "ffff6666-0000-0000-0000-000000000006.jsonl",
            [{"type": "user", "timestamp": f"2026-12-10T10:0{i}:00Z", "origin": {"kind": "human"},
              "message": {"content": text}}
             for i, text in enumerate(("FOO", "bar", "BAR", "aa", "bb", "it's fine"))],
        )
        for patterns, expected in [
            (("it's fine", "(?i)foo"), ("it's fine", "FOO")),
            (("(?i)foo", "bar"), ("FOO", "bar")),
            (("(?P<word>FOO)", "(?P<word>bar)"), ("FOO", "bar")),
            ((r"(a)\1", r"(b)\1"), ("aa", "bb")),
        ]:
            with self.subTest(patterns=patterns):
                r = self.run_sess("grep", *patterns, "-a")
                shown = self._run_jump(r.stdout, "ffff6666")
                self.assertEqual(shown.count(" · 命中"), len(expected))
                for word in expected:
                    self.assertIn(f"⟦{word}⟧", shown)

    def test_grep_jump_highlights_overlapping_tool_matches(self):
        # 第一个参数在末尾命中，长输出仍应围绕原文中最早的命中截取。
        text = "x" * 400 + " Refresh_Token " + "x" * 400 + " --version"
        self._write_jsonl(
            self.claude_root / "demo" / "aaaa1111-0000-0000-0000-000000000001.jsonl",
            [{"type": "user", "timestamp": "2026-12-10T10:00:00Z", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "cmd", "content": text},
            ]}}],
        )
        r = self.run_sess("grep", "-a", "-i", "-r", "tool", "--", "--version", "refresh_", "_token")
        shown = self._run_jump(r.stdout, "aaaa1111")
        self.assertIn("⟦Refresh_Token⟧", shown)
        self.assertNotIn("--version", shown)

    def test_antigravity_parent_and_subagent_roles(self):
        now = time.time()
        self.anti_root.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.anti_root / "conversation_summaries.db")
        db.execute(
            "create table conversation_summaries "
            "(conversation_id text, title text, nesting_depth int, parent_conversation_id text, agent_name text)"
        )
        parent_id = "11111111-aaaa-bbbb-cccc-000000000001"
        child_id = "22222222-aaaa-bbbb-cccc-000000000002"
        db.execute("insert into conversation_summaries values (?, ?, ?, ?, ?)", (parent_id, "Pipeline Debug", 0, None, ""))
        db.execute("insert into conversation_summaries values (?, ?, ?, ?, ?)", (child_id, "Sub Audit", 1, parent_id, "research"))
        db.commit()
        db.close()

        self._write_jsonl(
            self.anti_root / "brain" / parent_id / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {"type": "USER_INPUT", "created_at": "2026-12-10T11:00:00Z", "content": "<USER_REQUEST>排查构建超时</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "created_at": "2026-12-10T11:01:00Z", "content": "我先派子代理查日志。"},
            ],
            mtime=now - 20,
        )
        self._write_jsonl(
            self.anti_root / "brain" / child_id / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {
                    "type": "SYSTEM_MESSAGE",
                    "created_at": "2026-12-10T11:01:05Z",
                    "content": f"<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-10T11:01:05Z sender={parent_id} priority=high content=检查 CI 缓存命中率</SYSTEM_MESSAGE>",
                },
                {
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-10T11:02:00Z",
                    "content": "",
                    "tool_calls": [
                        {"name": "send_message", "args": {"Recipient": parent_id, "Message": "缓存键未包含锁文件哈希"}}
                    ],
                },
            ],
            mtime=now - 10,
        )

        # Without --sub, child conversation is skipped
        r_no_sub = self.run_sess("grep", "锁文件哈希", "-a", check=False)
        self.assertEqual(r_no_sub.returncode, 1)

        # With --sub, child report is matched with parent attribution
        r_sub = self.run_sess("grep", "锁文件哈希", "-a", "--sub")
        self.assertIn("11111111 的子代理 22222222", r_sub.stdout)
        self.assertIn("缓存键未包含锁文件哈希", r_sub.stdout)

        # Showing parent lists spawned subagent; showing child displays 任务书 and 汇报
        r_parent = self.run_sess("show", "11111111")
        self.assertIn("派出的子代理", r_parent.stdout)
        self.assertIn("22222222", r_parent.stdout)

        r_child = self.run_sess("show", "22222222")
        self.assertIn("【任务书", r_child.stdout)
        self.assertIn("【汇报", r_child.stdout)

    def _codex_file(self, name, sid, text, age=0):
        path = self.codex_root / "sessions" / "old" / name
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - age * 86400))
        self._write_jsonl(path, [
            {"type": "session_meta", "payload": {"id": sid, "cwd": "/example"}},
            {"type": "response_item", "timestamp": ts, "payload": {
                "type": "message", "role": "user", "content": [{"text": text}]}},
        ])
        return path

    def test_three_sources_and_shared_time_limits(self):
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._write_jsonl(self.claude_root / "demo" / "cccc3333.jsonl", [
            {"type": "user", "timestamp": ts, "message": {"content": "needle-claude"}}])
        self._write_jsonl(self.anti_root / "brain/aaaa1111/.system_generated/logs/transcript.jsonl", [
            {"type": "USER_INPUT", "created_at": ts, "content": "<USER_REQUEST>needle-anti</USER_REQUEST>"}])
        self._codex_file("new.jsonl", "019a0000-0001", "needle-codex")
        self._codex_file("older.jsonl", "019a0000-0002", "needle-older", age=10)
        self._codex_file("oldest.jsonl", "019a0000-0003", "needle-oldest", age=40)
        self.assertNotIn("Codex", self.run_sess("list", "-s", "claude").stdout)
        self.assertFalse(self.codex_cache.exists())
        listing = self.run_sess("list").stdout
        hits = self.run_sess("grep", "needle").stdout
        for source in ("claude", "anti", "codex"):
            self.assertIn("needle-" + source, listing)
            self.assertIn("needle-" + source, hits)
        self.assertNotIn("needle-older", listing)
        self.assertIn("needle-older", hits)
        self.assertNotIn("needle-oldest", hits)
        self.assertIn("⟦needle⟧-codex", self._run_jump(hits, "019a0000-0001"))
        only = self.run_sess("grep", "needle", "-s", "codex").stdout
        self.assertIn("needle-older", only)
        self.assertNotIn("needle-oldest", only)
        self.assertNotIn("needle-claude", only)
        self.assertNotIn("needle-older", self.run_sess("list", "-s", "codex").stdout)
        self.assertIn("needle-older", self.run_sess("list", "-d", "15", "-s", "codex").stdout)
        self.assertIn("needle-oldest", self.run_sess("grep", "needle", "-a", "-s", "codex").stdout)

    def test_codex_incremental_append_rename_delete_and_title(self):
        path = self._codex_file("open.jsonl", "thread-1", "first")
        stable = self._codex_file("stable.jsonl", "thread-2", "unchanged")
        self.assertIn("first", self.run_sess("show", "thread-1").stdout)
        # 不用运行时间猜测是否命中缓存，记录实际重新写入的页。
        db = sqlite3.connect(self.codex_cache)
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE writes(path TEXT);
            CREATE TRIGGER log_write AFTER INSERT ON sess_codex_pages BEGIN
                INSERT INTO writes VALUES (NEW.path);
            END;
        """)
        self._write_jsonl(self.codex_root / "session_index.jsonl", [{"id": "thread-1", "thread_name": "Renamed"}])
        self.assertIn("Renamed", self.run_sess("show", "thread-1").stdout)
        self.assertEqual(db.execute("SELECT * FROM writes").fetchall(), [])
        fragment = '{"type":"response_item","payload":{"type":"message","role":"assistant","content":[{"text":"second'
        with path.open("a") as fh:
            fh.write(fragment)
        self.assertIn("first", self.run_sess("show", "thread-1").stdout)
        with path.open("a") as fh:
            fh.write('"}]}}\n')
        self.assertIn("second", self.run_sess("grep", "second", "-a").stdout)
        self.assertEqual(db.execute("SELECT path FROM writes").fetchall(), [(str(path),)] * 2)
        moved = self.codex_root / "archived_sessions" / path.name
        moved.parent.mkdir()
        path.rename(moved)
        self.assertEqual(self.run_sess("show", "thread-1").stdout.count("second"), 1)
        moved.unlink()
        self.assertEqual(self.run_sess("show", "thread-1", check=False).returncode, 1)
        self.assertEqual(db.execute("SELECT count(*) FROM sess_codex_pages").fetchone(), (1,))

        stable.unlink()
        self.run_sess("list")
        self.assertEqual(db.execute("SELECT count(*) FROM sess_codex_pages").fetchone(), (0,))

    def test_codex_legacy_cache_and_failed_rebuild(self):
        self.codex_cache = self.codex_cache.with_suffix(".jsonl")
        self.env["SESS_CODEX_CACHE"] = str(self.codex_cache)
        self.codex_cache.parent.mkdir()
        legacy = '{"id":"archived"}\n'
        self.codex_cache.write_text(legacy)
        self._codex_file("new.jsonl", "thread-1", "first")
        self.run_sess("codex-build")
        self.assertEqual(self.codex_cache.read_text(), legacy)
        cache = self.codex_cache.with_name(self.codex_cache.name + ".sqlite3")
        saved = cache.read_bytes()
        self._write_jsonl(self.codex_root / "sessions/broken.jsonl", [{"type": "session_meta", "payload": {}}])
        self.assertNotEqual(self.run_sess("codex-build", check=False).returncode, 0)
        self.assertEqual(cache.read_bytes(), saved)
        self.assertIn("first", self.run_sess("show", "thread-1").stdout)

    def test_codex_cache_unwritable(self):
        self._codex_file("new.jsonl", "thread-1", "still searchable")
        self.codex_cache.parent.write_text("not a directory")
        result = self.run_sess("grep", "searchable")
        self.assertIn("still searchable", result.stdout)
        self.assertIn("无法保存", result.stderr)

    def test_missing_zstd_keeps_plain_and_other_sources(self):
        self._codex_file("new.jsonl", "thread-1", "plain")
        self._write_jsonl(self.claude_root / "demo" / "cccc3333.jsonl", [
            {"type": "user", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": "claude-only"}}])
        for name in ("one", "two"):
            (self.codex_root / f"sessions/{name}.jsonl.zst").write_bytes(b"unavailable")
        code = ("import runpy,sys;sys.modules['compression']=sys.modules['zstandard']=None;"
                "runpy.run_path(sys.argv.pop(1),run_name='__main__')")
        r = subprocess.run([sys.executable, "-c", code, str(SESS_BIN), "list", "-a"],
                           env=self.env, capture_output=True, text=True, check=True)
        self.assertIn("plain", r.stdout)
        self.assertIn("claude-only", r.stdout)
        self.assertEqual(r.stderr.count("zstandard"), 1)

    def test_format_switch_and_live_tool_output(self):
        if not sess.zstd:
            self.skipTest("no zstd decoder")
        path = self._codex_file("same.jsonl", "thread-1", "shared")
        self.assertIn("shared", self.run_sess("list").stdout)
        compressed = path.with_suffix(".jsonl.zst")
        compressed.write_bytes(sess.zstd.compress(path.read_bytes()))
        path.unlink()
        self.assertIn("shared", self.run_sess("show", "thread-1").stdout)
        self._codex_file(path.name, "thread-1", "reopened")
        with path.open("a") as fh:
            fh.write(json.dumps({"type": "response_item", "payload": {
                "type": "function_call_output", "output": "tool-result"}}) + "\n")
        self.assertIn("reopened", self.run_sess("show", "thread-1").stdout)
        self.assertNotIn("shared", self.run_sess("show", "thread-1").stdout)
        self.assertIn("tool-result", self.run_sess("show", "thread-1", "--tools").stdout)
        self.assertIn("tool-result", self.run_sess("grep", "-r", "tool", "-a", "tool-result").stdout)

    def test_codex_build_and_subagent_ordinal_slicing(self):
        if not sess.zstd:
            self.skipTest("no zstd decoder")

        def write_zst(path: Path, records: list[dict]):
            path.parent.mkdir(parents=True, exist_ok=True)
            data = ("\n".join(json.dumps(x, ensure_ascii=False) for x in records) + "\n").encode("utf-8")
            path.write_bytes(sess.zstd.compress(data))

        self._write_jsonl(self.codex_root / "session_index.jsonl", [{"id": "019a0000-0001", "thread_name": "Codex Migration"}])
        # Main session split across two files (paged continuation)
        write_zst(
            self.codex_root / "sessions" / "2026" / "12" / "main_p1.jsonl.zst",
            [
                {"type": "session_meta", "payload": {"id": "019a0000-0001", "cwd": "/tmp/app"}},
                {"type": "response_item", "ordinal": 1, "timestamp": "2026-12-01T08:00:00Z", "payload": {"type": "message", "role": "user", "content": [{"text": "升级数据库 schema"}]}},
            ],
        )
        write_zst(
            self.codex_root / "archived_sessions" / "main_p2.jsonl.zst",
            [
                {"type": "session_meta", "payload": {"id": "019a0000-0001", "cwd": "/tmp/app"}},
                {"type": "response_item", "ordinal": 2, "timestamp": "2026-12-01T08:05:00Z", "payload": {"type": "message", "role": "assistant", "content": [{"text": "已生成 alembic 迁移脚本"}]}},
            ],
        )
        # Subagent with inherited history before subagent_history_start_ordinal=5
        write_zst(
            self.codex_root / "sessions" / "2026" / "12" / "sub.jsonl.zst",
            [
                {
                    "type": "session_meta",
                    "payload": {
                        "id": "019a0000-0002",
                        "source": {"subagent": "worker"},
                        "parent_thread_id": "019a0000-0001",
                        "agent_path": "/root/sql_checker",
                        "agent_nickname": "sql",
                        "subagent_history_start_ordinal": 5,
                        "cwd": "/tmp/app",
                    },
                },
                {"type": "response_item", "ordinal": 2, "timestamp": "2026-12-01T08:01:00Z", "payload": {"type": "message", "role": "assistant", "content": [{"text": "INHERITED_SHOULD_BE_DROPPED"}]}},
                {"type": "response_item", "ordinal": 5, "timestamp": "2026-12-01T08:06:00Z", "payload": {"type": "agent_message", "author": "/root", "content": [{"text": "核对索引锁表风险"}]}},
            ],
        )
        # Internal approval subagent should be skipped entirely
        write_zst(
            self.codex_root / "sessions" / "2026" / "12" / "approval.jsonl.zst",
            [{"type": "session_meta", "payload": {"id": "019a0000-9999", "source": {"subagent": {"other": "guardian"}}}}],
        )

        r_build = self.run_sess("codex-build")
        self.assertIn("主会话 1 场，派出的子代理 1 个；跳过内部安全审批子代理 1 个", r_build.stdout)

        r_grep = self.run_sess("grep", "INHERITED_SHOULD_BE_DROPPED", "-s", "codex", "-a", "--sub", check=False)
        self.assertEqual(r_grep.returncode, 1)

        r_show = self.run_sess("show", "019a0000-0001", "-s", "codex")
        self.assertIn("升级数据库 schema", r_show.stdout)
        self.assertIn("alembic 迁移脚本", r_show.stdout)


if __name__ == "__main__":
    unittest.main()
