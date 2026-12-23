import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BLOG_STUDIO = ROOT / "blog-studio"
PAGE = (ROOT / "index.html").read_text(encoding="utf-8")
TOOLS = (ROOT / "ui" / "tools.js").read_text(encoding="utf-8")
APP = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
DAYS = (ROOT / "ui" / "days.js").read_text(encoding="utf-8")
SITE = (ROOT / "ui" / "site.js").read_text(encoding="utf-8")
WIDGETS = (ROOT / "ui" / "widgets.js").read_text(encoding="utf-8")


def section(name):
    """Markup of one page of the program."""
    match = re.search(
        rf'<section [^>]*data-page="{name}".*?(?=<section [^>]*data-page=|</main>)', PAGE, re.DOTALL
    )
    if not match:
        raise AssertionError(f"Page not found: {name}")
    return match[0]


def function_body(source, name):
    match = re.search(
        rf"function\s+{re.escape(name)}\([^)]*\)\s*\{{(?P<body>.*?)\n\}}",
        source,
        re.DOTALL,
    )
    if not match:
        raise AssertionError(f"JavaScript function not found: {name}")
    return match.group("body")


class QqPageTests(unittest.TestCase):
    def test_every_element_the_script_uses_is_on_the_page(self):
        script = (ROOT / "ui" / "qq.js").read_text(encoding="utf-8")
        page = section("settings")
        for name in set(re.findall(r'\$\("(\w+)"\)', script)):
            self.assertIn(f'id="{name}"', page)
        self.assertLess(PAGE.index("/ui/qq.js"), PAGE.index("/ui/app.js"))

    def test_startup_switch_is_only_shown_where_it_works(self):
        self.assertIn('id="startupSetting" hidden', PAGE)
        self.assertIn("startup.supported", function_body(APP, "renderStartup"))


class DaysPageTests(unittest.TestCase):
    def test_every_element_the_script_uses_is_on_the_page(self):
        used = set(re.findall(r'\$\("(\w+)"\)', DAYS))
        self.assertEqual({name for name in used if f'id="{name}"' not in PAGE}, set())
        self.assertLess(PAGE.index("/ui/days.js"), PAGE.index("/ui/app.js"))

    def test_a_day_looks_like_the_messages_of_a_member(self):
        self.assertIn("letterNode(message, view)", function_body(DAYS, "drawDay"))
        self.assertIn('class="timeline" id="dayLetters"', section("days"))


class MemoriesPageTests(unittest.TestCase):
    def script(self, name):
        source = (ROOT / "ui" / f"{name}.js").read_text(encoding="utf-8")
        self.assertLess(PAGE.index(f"/ui/{name}.js"), PAGE.index("/ui/app.js"))
        return source

    def test_every_element_the_scripts_use_is_on_the_page(self):
        for name in ("memories", "player", "finder"):
            used = set(re.findall(r'\$\("(\w+)"\)', self.script(name)))
            self.assertEqual({item for item in used if f'id="{item}"' not in PAGE}, set())

    def test_every_picture_a_script_asks_for_exists(self):
        scripts = APP + DAYS + "".join(map(self.script, ("memories", "player", "finder")))
        used = set(re.findall(r'\bicon\("(\w+)"\)', scripts)) | set(re.findall(r'#i-(\w+)"/>', PAGE))
        used |= set(re.findall(r'\bplace\([^,]+, "(\w+)"', scripts))
        self.assertEqual({name for name in used if f'id="i-{name}"' not in PAGE}, set())

    def test_memories_show_messages_in_the_style_of_the_message_site(self):
        source = self.script("memories")
        for name in ("moreFavorites", "drawThen"):
            self.assertIn("letterNode(message, ", function_body(source, name))
        self.assertIn('class="timeline plain" id="thenLetters"', section("memories"))

    def test_the_heart_does_not_change_the_look_of_a_message(self):
        style = (ROOT / "ui" / "app.css").read_text(encoding="utf-8")
        rule = re.search(r"\.letter \.heart \{([^}]*)\}", style)[1]
        self.assertIn("opacity: 0", rule)

    def test_wallpaper_button_is_only_shown_where_it_works(self):
        self.assertRegex(PAGE, r'id="viewerWallpaper"[^>]* hidden>')
        self.assertIn("app.wallpaper.supported", function_body(APP, "openViewer"))

    def test_voices_go_on_when_the_page_changes(self):
        self.assertIn("playing === player.audio", function_body(APP, "stopMedia"))


class MessageServiceSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = PAGE + TOOLS

    def test_session_refresh_does_not_override_manual_service_selection(self):
        body = function_body(self.source, "updateSessionRevision")
        self.assertNotIn("applySessionService", body)

    def test_new_capture_and_initial_load_still_select_captured_service(self):
        polling = function_body(self.source, "startSessionPolling")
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

    def test_telegram_routing_and_daily_report_panel_is_in_the_settings(self):
        self.assertIn('id="telegramRoutingHeading"', section("settings"))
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

    def test_telegram_template_editor_is_in_the_settings(self):
        self.assertIn('id="telegramTemplateHeading"', section("settings"))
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

    def test_telegram_button_console_status_is_in_the_settings(self):
        self.assertIn('id="telegramConsoleHeading"', section("settings"))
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

    def test_token_maintenance_panel_is_safe_and_in_the_settings(self):
        self.assertIn('id="tokenMaintenanceHeading"', section("settings"))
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
            "/api/token-maintenance/${action}",
        ):
            self.assertIn(path, self.source)
        renderer = function_body(self.source, "renderTokenMaintenance")
        self.assertIn("textContent", renderer)
        self.assertNotIn("innerHTML", renderer)
        for button in ("loginNogizakaTokenBtn", "loginHinatazakaTokenBtn"):
            self.assertIn(f'els.{button}, "login")', self.source)

    def test_no_browser_extension_is_needed(self):
        for leftover in ("Chrome 扩展", "配对码", "pairing_code", "extension_"):
            self.assertNotIn(leftover, self.source)


class ManagementPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = PAGE + TOOLS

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

    def test_every_element_the_scripts_use_exists(self):
        ids = re.findall(r'\bid="([^"]+)"', PAGE)
        self.assertEqual(len(ids), len(set(ids)))
        used = set(re.findall(r'\$\("([\w-]+)"\)', APP))
        used |= set(re.findall(r'querySelector\("#([\w-]+)"\)', TOOLS))
        self.assertEqual(used - set(ids), set())
        icons = set(re.findall(r'(?:icon|toolButton)\("(\w+)"', APP))
        self.assertEqual({f"i-{name}" for name in icons} - set(ids), set())

    def test_every_navigation_target_has_a_page_or_tab(self):
        pages = set(re.findall(r'data-page="(\w+)"', PAGE))
        self.assertEqual(set(re.findall(r'data-goto="(\w+)"', PAGE)) - pages, set())
        for _, group, buttons in re.findall(
            r'<(\w+) [^>]*data-tabs="(\w+)"[^>]*>(.*?)</\1>', PAGE, re.DOTALL
        ):
            panels = re.findall(rf'data-tab-of="{group}" data-tab="(\w+)"', PAGE)
            self.assertEqual(sorted(re.findall(r'data-tab="(\w+)"', buttons)), sorted(panels))

    def test_nothing_falls_back_to_browser_dialogs(self):
        for source in (TOOLS, APP, DAYS, WIDGETS):
            self.assertNotRegex(source, r"(?<![\w.])(?:window\.)?(?:alert|confirm|prompt)\(")

    def test_no_control_opens_a_popup_drawn_by_the_browser(self):
        studio = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        for page in (PAGE, studio):
            self.assertNotRegex(page, r'type="(?:date|time|datetime-local|month|week|color)"')
            self.assertNotIn("<datalist", page)

    def test_archived_text_is_never_inserted_as_markup(self):
        self.assertNotIn("innerHTML", APP + DAYS + WIDGETS + SITE)


class BlogRssUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = PAGE + TOOLS

    def test_blog_rss_management_is_in_the_settings(self):
        settings = section("settings")
        for name in ("siteEnabled", "siteMatrix", "siteServer", "siteKey", "siteTry", "sitePictures", "sitePng"):
            self.assertIn(f'id="{name}"', settings)
        self.assertIn('data-src="/blog-studio/"', section("studio"))
        for path in ("/api/blog/status", "/api/site/settings", "/api/site/try-server"):
            self.assertIn(path, SITE)

    def test_messages_and_posts_keep_their_original_layout(self):
        browse = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        studio = (ROOT / "ui" / "tools.js").read_text(encoding="utf-8")
        # The messages share the classes of the Message template in the studio.
        for name in ("msg-avatar", "msg-head", "msg-meta", "msg-time", "dots", "video-wrap",
                     "play-mark", "no-audio", "media-caption", "audio-player", "audio-play"):
            self.assertIn(name, studio)
            self.assertIn(f'"{name}"', browse)
        official = (BLOG_STUDIO / "styles.css").read_text(encoding="utf-8")
        for name in ("blog-kicker", "blog-title-row", "blog-title", "blog-date", "blog-share", "blog-body"):
            self.assertIn(f".{name}", official)
            self.assertIn(f'"{name}"', SITE)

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
