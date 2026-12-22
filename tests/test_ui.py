import re
import json
import unittest
from pathlib import Path


INDEX_HTML = Path(__file__).resolve().parents[1] / "index.html"
BLOG_STUDIO = Path(__file__).resolve().parents[1] / "blog-studio"


def function_body(source, name):
    match = re.search(
        rf"function\s+{re.escape(name)}\([^)]*\)\s*\{{(?P<body>.*?)\n\s{{4}}\}}",
        source,
        re.DOTALL,
    )
    if not match:
        raise AssertionError(f"JavaScript function not found: {name}")
    return match.group("body")


class MessageServiceSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = INDEX_HTML.read_text(encoding="utf-8")

    def test_pairing_code_refresh_does_not_override_manual_service_selection(self):
        body = function_body(self.source, "updateExtensionPairingCode")
        self.assertNotIn("applySessionService", body)

    def test_new_capture_and_initial_load_still_select_captured_service(self):
        polling = function_body(self.source, "startExtensionStatusPolling")
        initialization = function_body(self.source, "initializeMessageImport")

        self.assertRegex(
            polling,
            r"if\s*\(status\.connected\s*&&\s*changed\)\s*\{\s*applySessionService",
        )
        self.assertIn("applySessionService(status);", initialization)

    def test_telegram_ui_sends_multiple_targets(self):
        self.assertIn("function splitTelegramChatIds(value)", self.source)
        self.assertIn("chat_ids: chatIds", self.source)
        self.assertIn("state.telegramServerChatIds", self.source)
        self.assertIn("跳过重复", self.source)

    def test_one_click_paid_subscription_pipeline_is_available(self):
        self.assertIn('id="enableAutoSubscribedBtn"', self.source)
        self.assertIn("function enableAutoSubscribedWatch()", self.source)
        self.assertIn('/api/watch/enable-auto-subscribed', self.source)
        self.assertIn('chat_ids: telegram.chatIds', self.source)

    def test_telegram_routing_and_daily_report_panel_is_in_right_sidebar(self):
        right = self.source.index('class="workspace workspace-right"')
        routing = self.source.index('id="telegramRoutingHeading"')
        self.assertGreater(routing, right)
        for element_id in (
            "telegramContentTargets",
            "telegramNotificationTargets",
            "telegramTokenWarningTargets",
            "telegramReportTargets",
            "telegramDailyReportEnabled",
            "saveTelegramRoutingBtn",
            "sendDueDailyReportBtn",
            "telegramRoutingStatus",
        ):
            self.assertIn(f'id="{element_id}"', self.source)
        self.assertIn('/api/telegram/routing', self.source)
        self.assertIn('/api/reports/daily/send-due', self.source)
        renderer = function_body(self.source, "renderTelegramRouting")
        self.assertNotIn("innerHTML", renderer)
        self.assertIn("setTelegramRoutingStatus", renderer)

    def test_telegram_template_editor_is_in_right_sidebar(self):
        right = self.source.index('class="workspace workspace-right"')
        template = self.source.index('id="telegramTemplateHeading"')
        self.assertGreater(template, right)
        for element_id in (
            "telegramTemplateEnabled",
            "telegramTextTemplate",
            "telegramMediaTemplate",
            "telegramTemplatePreviewType",
            "saveTelegramTemplateBtn",
            "restoreTelegramTemplateBtn",
            "testTelegramTemplateBtn",
            "telegramTemplatePreview",
        ):
            self.assertIn(f'id="{element_id}"', self.source)
        for path in (
            "/api/telegram/template",
            "/api/telegram/template/preview",
            "/api/telegram/template/test",
        ):
            self.assertIn(path, self.source)
        preview = function_body(self.source, "requestTelegramTemplatePreview")
        self.assertIn("textContent", preview)
        self.assertNotIn("innerHTML", preview)
        self.assertIn("void refreshTelegramTemplate();", self.source)

    def test_telegram_button_console_status_is_in_right_sidebar(self):
        right = self.source.index('class="workspace workspace-right"')
        console = self.source.index('id="telegramConsoleHeading"')
        self.assertGreater(console, right)
        for element_id in (
            "refreshTelegramConsoleBtn",
            "telegramConsoleBotToken",
            "saveTelegramConsoleBotBtn",
            "clearTelegramConsoleBotBtn",
            "telegramConsoleStatus",
        ):
            self.assertIn(f'id="{element_id}"', self.source)
        self.assertIn('/api/telegram/console', self.source)
        self.assertIn('/api/telegram/console/config', self.source)
        renderer = function_body(self.source, "refreshTelegramConsole")
        self.assertIn("textContent", renderer)
        self.assertNotIn("innerHTML", renderer)
        self.assertIn("void refreshTelegramConsole();", self.source)

    def test_token_maintenance_panel_is_safe_and_in_right_sidebar(self):
        right = self.source.index('class="workspace workspace-right"')
        panel = self.source.index('id="tokenMaintenanceHeading"')
        self.assertGreater(panel, right)
        for element_id in (
            "tokenMaintenanceEnabled",
            "tokenMaintenanceNotifySuccess",
            "tokenMaintenanceNogizakaEnabled",
            "tokenMaintenanceHinatazakaEnabled",
            "tokenMaintenanceMinutes",
            "saveTokenMaintenanceBtn",
            "refreshNogizakaTokenBtn",
            "refreshHinatazakaTokenBtn",
            "loginNogizakaTokenBtn",
            "loginHinatazakaTokenBtn",
            "tokenMaintenanceStatus",
        ):
            self.assertIn(f'id="{element_id}"', self.source)
        for path in (
            "/api/token-maintenance/status",
            "/api/token-maintenance/config",
            "/api/token-maintenance/refresh",
        ):
            self.assertIn(path, self.source)
        renderer = function_body(self.source, "renderTokenMaintenance")
        self.assertIn("textContent", renderer)
        self.assertNotIn("innerHTML", renderer)
        request = function_body(self.source, "requestTokenMaintenance")
        self.assertNotIn("/api/token-maintenance/login", request)
        self.assertIn("window.open", function_body(self.source, "openMaintenanceMessageSite"))
        self.assertIn("当前 Chrome 扩展", self.source)
        self.assertNotIn("普通专用 Chrome", self.source)


class ChromeExtensionMaintenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1] / "chrome-extension"
        cls.manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        cls.worker = (root / "service-worker.js").read_text(encoding="utf-8")
        cls.source = INDEX_HTML.read_text(encoding="utf-8")

    def test_extension_uses_allowlisted_web_request_without_debugger(self):
        self.assertEqual(self.manifest["version"], "1.3.0")
        self.assertIn("webRequest", self.manifest["permissions"])
        self.assertNotIn("debugger", self.manifest["permissions"])
        self.assertIn("https://api.message.nogizaka46.com/*", self.manifest["host_permissions"])
        self.assertIn("https://api.message.hinatazaka46.com/*", self.manifest["host_permissions"])
        self.assertIn("chrome.webRequest.onBeforeSendHeaders", self.worker)
        self.assertNotIn("chrome.debugger", self.worker)

    def test_extension_refreshes_in_inactive_current_chrome_tab(self):
        self.assertIn('active: false', self.worker)
        self.assertIn('chrome.runtime.onStartup', self.worker)
        self.assertIn('/api/extension/maintenance/poll', self.worker)
        self.assertIn('/api/extension/maintenance/failure', self.worker)
        self.assertIn('tokenFingerprints', self.worker)
        self.assertNotIn('tokenVault', self.worker)

    def test_failure_and_delivery_management_panel_uses_expected_apis(self):
        for element_id in (
            "operationsStatus",
            "failureQueue",
            "failureQueueCount",
            "deliveryLedger",
            "deliveryLedgerCount",
            "refreshOperationsBtn",
        ):
            self.assertIn(f'id="{element_id}"', self.source)
        for path in (
            "/api/watch/failures?limit=100",
            "/api/watch/failures/retry",
            "/api/watch/failures/dismiss",
            "/api/telegram/deliveries?limit=100",
            "/api/telegram/deliveries/forget",
            "/api/telegram/deliveries/assume",
        ):
            self.assertIn(path, self.source)

    def test_management_panel_renders_remote_text_without_inner_html(self):
        element_factory = function_body(self.source, "operationElement")
        failure_renderer = function_body(self.source, "renderFailureQueue")
        delivery_renderer = function_body(self.source, "renderDeliveryLedger")

        self.assertIn("element.textContent = String(text)", element_factory)
        self.assertNotIn("innerHTML", element_factory)
        self.assertNotIn("innerHTML", failure_renderer)
        self.assertNotIn("innerHTML", delivery_renderer)
        self.assertIn("operationElement", failure_renderer)
        self.assertIn("operationElement", delivery_renderer)

    def test_desktop_layout_separates_import_preview_and_telegram(self):
        left = self.source.index('class="workspace workspace-left"')
        center = self.source.index('class="preview-shell"')
        right = self.source.index('class="workspace workspace-right"')

        self.assertLess(left, center)
        self.assertLess(center, right)
        self.assertIn('aria-label="获取与导入"', self.source)
        self.assertIn('aria-label="示例图预览"', self.source)
        self.assertIn('aria-label="Telegram 同步与后台"', self.source)
        self.assertRegex(
            self.source,
            r"grid-template-columns:\s*minmax\(300px, 380px\)\s*"
            r"minmax\(560px, 720px\)\s*minmax\(300px, 380px\)",
        )

    def test_desktop_sidebars_scroll_independently(self):
        self.assertIn("@media (min-width: 1232px)", self.source)
        self.assertRegex(
            self.source,
            r"\.workspace-left,\s*\.workspace-right\s*\{[^}]*"
            r"height:\s*calc\(100vh - 36px\);[^}]*"
            r"overflow-y:\s*auto;[^}]*"
            r"overscroll-behavior:\s*contain;",
        )
        self.assertRegex(
            self.source,
            r"html,\s*body\s*\{[^}]*height:\s*100%;[^}]*overflow:\s*hidden;",
        )
        self.assertIn("@media (max-width: 1231px)", self.source)
        self.assertIn("@media (max-width: 980px)", self.source)


class BlogRssUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = INDEX_HTML.read_text(encoding="utf-8")

    def test_blog_rss_management_is_in_the_right_sidebar(self):
        right = self.source.split('class="workspace workspace-right"', 1)[1]
        self.assertIn('id="blogRssHeading"', right)
        self.assertIn('id="blogRssEnabled"', right)
        self.assertIn('id="blogRssRenderPng"', right)
        self.assertIn('href="/blog-studio/"', right)
        self.assertIn('localApi("/api/blog/status")', self.source)
        self.assertIn('localApi("/api/blog/config"', self.source)

    def test_integrated_blog_studio_keeps_current_and_batch_png_export(self):
        index = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        app = (BLOG_STUDIO / "app.js").read_text(encoding="utf-8")
        self.assertIn("下载当前 PNG", index)
        self.assertIn("批量 PNG", index)
        self.assertIn('request("/api/blog/fetch-rss"', app)
        self.assertIn('request("/api/blog/translate"', app)

    def test_blog_studio_has_secure_key_and_manual_telegram_actions(self):
        index = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        app = (BLOG_STUDIO / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="saveApiKeyButton"', index)
        self.assertIn('id="deleteApiKeyButton"', index)
        self.assertIn('id="sendTelegramButton"', index)
        self.assertIn('request("/api/blog/credentials"', app)
        self.assertIn('request("/api/blog/credentials/delete"', app)
        self.assertIn('/api/blog/manual-upload?', app)
        self.assertIn('request("/api/blog/manual-send"', app)
        self.assertNotIn("apiKey: els.apiKey.value", app)
        compatibility = (BLOG_STUDIO / "cloudflare-patch.js").read_text(encoding="utf-8")
        self.assertNotIn("apiKey: apiKey.value", compatibility)
        self.assertNotIn('apiKey.addEventListener("input", save)', compatibility)


if __name__ == "__main__":
    unittest.main()
