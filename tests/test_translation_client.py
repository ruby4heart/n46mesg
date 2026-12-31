"""Exercise the browser translation response handling with mocked API replies."""

import shutil
import subprocess
import unittest
from pathlib import Path


TOOLS_JS = Path(__file__).resolve().parents[1] / "ui" / "tools.js"


@unittest.skipUnless(shutil.which("node"), "Node.js is needed for browser JS tests")
class TranslationClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = TOOLS_JS.read_text(encoding="utf-8")
        cls.request_source = source[
            source.index("async function requestTranslationBatch("):
            source.index("async function translateImportedMessages(")
        ]
        cls.helper_source = source[
            source.index("function extractResponseText(data) {"):
            source.index("function extractTimeValue(parsed) {")
        ]

    def run_javascript(self, assertions):
        script = (
            'const assert = require("node:assert/strict");\n'
            + self.request_source
            + self.helper_source
            + "\n(async () => {\n"
            + assertions
            + "\n})().catch((error) => { console.error(error); process.exitCode = 1; });\n"
        )
        result = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,  # a busy computer may need long to start it
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_deepseek_empty_json_response_is_retried(self):
        self.run_javascript(
            """
            const requests = [];
            const responses = [
              { choices: [{ message: { content: "" }, finish_reason: "stop" }] },
              { choices: [{ message: { content: '{"translations":[{"id":"1","translation_zh":"你好"}]}' }, finish_reason: "stop" }] }
            ];
            global.fetch = async (_url, options) => {
              requests.push(JSON.parse(options.body));
              return { ok: true, json: async () => responses.shift() };
            };
            const result = await requestTranslationBatch(
              "deepseek", { key: "test-key", model: "test-model" }, [{ id: "1", text: "こんにちは" }]
            );
            assert.equal(result[0].translation_zh, "你好");
            assert.equal(requests.length, 2);
            assert.equal(requests[0].max_tokens, 5000);
            assert.equal(requests[1].max_tokens, 10000);
            """
        )

    def test_openai_incomplete_response_is_retried_and_output_parts_are_read(self):
        self.run_javascript(
            """
            let calls = 0;
            global.fetch = async () => {
              calls += 1;
              return { ok: true, json: async () => calls === 1
                ? { status: "incomplete", incomplete_details: { reason: "max_output_tokens" }, output: [] }
                : { status: "completed", output_text: "", output: [{ type: "message", content: [
                    { type: "output_text", text: '{"translations":[{"id":"1","translation_zh":"你好"}]}' }
                  ] }] }
              };
            };
            const result = await requestTranslationBatch(
              "openai", { key: "test-key", model: "test-model" }, [{ id: "1", text: "こんにちは" }]
            );
            assert.equal(calls, 2);
            assert.equal(result[0].translation_zh, "你好");
            """
        )

    def test_the_slang_of_fans_is_put_right(self):
        self.run_javascript(
            """
            assert.equal(properWords(" 爱豆为大家打 Call，站在C位，饭撒 "), "偶像为大家打 Call，站在C位，饭撒");
            assert.equal(properWords("第一次当 center，里 center，表题曲完售"), "第一次当C位，第二排中央，表题曲完售");
            assert.equal(properWords("红豆、ABC位、学生写的信"), "红豆、ABC位、学生写的信");
            assert.equal(properWords(undefined), "");
            """
        )

    def test_missing_translations_fail_after_one_retry(self):
        self.run_javascript(
            """
            let calls = 0;
            global.fetch = async () => {
              calls += 1;
              return { ok: true, json: async () => ({ choices: [{ message: {
                content: '{"translations":[{"id":"1","translation_zh":"你好"}]}'
              }, finish_reason: "stop" }] }) };
            };
            await assert.rejects(
              requestTranslationBatch("deepseek", { key: "test-key", model: "test-model" }, [
                { id: "1", text: "こんにちは" }, { id: "2", text: "こんばんは" }
              ]), /遗漏了部分消息译文/
            );
            assert.equal(calls, 2);
            """
        )

    def test_authentication_error_is_not_retried(self):
        self.run_javascript(
            """
            let calls = 0;
            global.fetch = async () => {
              calls += 1;
              return { ok: false, status: 401, json: async () => ({ error: { message: "bad key" } }) };
            };
            await assert.rejects(
              requestTranslationBatch("deepseek", { key: "test-key", model: "test-model" }, [
                { id: "1", text: "こんにちは" }
              ]), /bad key/
            );
            assert.equal(calls, 1);
            """
        )


if __name__ == "__main__":
    unittest.main()
