import re
import unittest
from pathlib import Path

import backdrops
from blog_rss import HINATAZAKA_NAMES, MEMBER_PROFILES

ROOT = Path(__file__).resolve().parents[1]
BLOG_STUDIO = ROOT / "blog-studio"
PAGE = (ROOT / "index.html").read_text(encoding="utf-8")
TOOLS = (ROOT / "ui" / "tools.js").read_text(encoding="utf-8")
APP = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
DAYS = (ROOT / "ui" / "days.js").read_text(encoding="utf-8")
SITE = (ROOT / "ui" / "site.js").read_text(encoding="utf-8")
WIDGETS = (ROOT / "ui" / "widgets.js").read_text(encoding="utf-8")
SETTINGS = (ROOT / "ui" / "settings.js").read_text(encoding="utf-8")
GUIDE = (ROOT / "ui" / "guide.js").read_text(encoding="utf-8")
OLD_DATA = (ROOT / "ui" / "olddata.js").read_text(encoding="utf-8")
STYLE = (ROOT / "ui" / "app.css").read_text(encoding="utf-8")


def ui_file(name):
    return (ROOT / "ui" / name).read_text(encoding="utf-8")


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


class TimelineTests(unittest.TestCase):
    timeline = (ROOT / "ui" / "timeline.js").read_text(encoding="utf-8")
    letter = (ROOT / "ui" / "letter.js").read_text(encoding="utf-8")
    review = (ROOT / "ui" / "review.js").read_text(encoding="utf-8")

    def test_every_element_and_address_the_scripts_use_exists(self):
        for name in re.findall(r'\$\("(\w+)"\)', self.timeline + self.letter):
            self.assertIn(f'id="{name}"', PAGE)
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        for path in re.findall(r'["`](/api/[\w/.-]+)', self.timeline + self.letter):
            self.assertIn(f'"{path}"', server)

    def test_what_lies_over_the_messages_is_not_part_of_them(self):
        reading = re.search(r'<div class="reading" id="reading">.*?</div>\s*<button.*?</div>', PAGE, re.DOTALL)[0]
        self.assertRegex(reading, r'id="timeline"[^>]*></div>')
        for name in ("timeRuler", "toUnread", "toLatest"):
            self.assertIn(f'id="{name}"', reading)
        for name in ("time-ruler", "to-unread", "to-latest"):
            self.assertRegex(STYLE, rf"\.{name} {{ position: absolute")

    def test_the_groups_are_shown_by_their_marks(self):
        for world in ("nogizaka", "hinatazaka"):
            self.assertIn(f'id="mark-{world}"', PAGE)
            button = re.search(rf'<button[^>]*data-world-choice="{world}".*?</button>', PAGE, re.DOTALL)[0]
            self.assertIn(f'href="#mark-{world}"', button)
            self.assertIn("aria-label=", button)

    def test_long_messages_are_never_cut_in_the_year_in_review(self):
        self.assertIn("Infinity", function_body(self.review, "wordRows"))
        self.assertNotIn("…", function_body(self.review, "wordPages") + function_body(self.review, "drawWords"))
        self.assertIn("draw.seconds", self.review)


class NextPlaceTests(unittest.TestCase):
    timeline = TimelineTests.timeline

    def test_reading_goes_on_with_the_next_member(self):
        self.assertIn("offerNext()", function_body(APP, "drawTimeline"))
        self.assertIn("hasNewer", function_body(self.timeline, "offerNext"))
        self.assertIn('"ArrowDown"', function_body(APP, "connectKeys"))

    def test_every_kind_of_notification_leads_somewhere(self):
        body = function_body(APP, "followNotice")
        told = (ROOT / "server.py").read_text(encoding="utf-8") + (ROOT / "background.py").read_text(encoding="utf-8")
        for name in ("page", "tab", "service", "kind", "article", "day", "entry", "group", "message"):
            self.assertIn(f"place.{name}", body)
            self.assertIn(f'"{name}": ', told + '"article": ')
        self.assertIn("window.followNotice", (ROOT / "main_window.py").read_text(encoding="utf-8"))
        self.assertIn("await followNotice()", function_body(APP, "start"))

    def test_files_are_only_copied_where_that_works(self):
        self.assertIn("canCopy(message) && {", function_body(APP, "mediaMenu"))
        self.assertIn("canCopy(app.viewer.items[app.viewer.index])", APP)  # Ctrl+C as well
        self.assertIn('const canCopy = (message) => app.wallpaper.supported || (message.type === "photo" && ', APP)


class SlowPictureTests(unittest.TestCase):
    """Six requests at a time are all a window has; pictures may not take them all."""

    def test_pictures_of_the_official_sites_wait_in_line(self):
        numbers = [int(re.search(rf"const {name} = (\d+)", SITE)[1]) for name in ("PICTURES_AT_ONCE", "THUMBS_AT_ONCE")]
        self.assertLess(numbers[0], 6)
        self.assertLess(numbers[1], numbers[0])
        front = (ROOT / "ui" / "front.js").read_text(encoding="utf-8")
        self.assertNotRegex(SITE + front, r'h\("img", \{[^}]*src:')
        self.assertIn("sitePicture(preview", function_body(APP, "mediaTile"))

    def test_a_photo_that_failed_can_be_asked_for_again(self):
        self.assertIn("再试一次", function_body(SITE, "blogPhoto"))

    def test_escape_leads_back_to_the_front(self):
        self.assertIn("closeArticle(site[app.page])", function_body(APP, "connectKeys"))


class SlowAnswerTests(unittest.TestCase):
    """What is on the page stays there until the answer comes; it may be clicked, and more may be asked meanwhile."""

    def test_a_photo_that_is_not_in_the_new_list_is_shown_alone(self):
        self.assertIn("media.includes(message) ? media : [message]", function_body(APP, "openChatMedia"))

    def test_a_message_that_is_no_longer_loaded_has_no_menu(self):
        body = function_body(APP, "describeTarget")
        self.assertLess(body.index("if (listedMessage && !message) return [];"), body.index("letterMenu(message"))

    def test_only_the_last_question_is_answered(self):
        for name in ("loadTimeline", "loadOlder", "loadNewer"):
            self.assertIn("turn", function_body(APP, name))
        poster, pictures = ((ROOT / "ui" / name).read_text(encoding="utf-8") for name in ("poster.js", "pictures.js"))
        self.assertIn("poster.wanted", poster)
        self.assertIn("asked", function_body(pictures, "choosePortrait"))

    def test_a_voice_is_never_heard_without_its_button(self):
        for name, script in (("drawTimeline", "app"), ("drawDay", "days"), ("drawMemories", "memories")):
            self.assertIn("quietIfGone()", function_body((ROOT / "ui" / f"{script}.js").read_text(encoding="utf-8"), name))


class HostedPageTests(unittest.TestCase):
    """On a rented server the page may be opened without https, and on a telephone."""

    def test_the_page_starts_without_https(self):
        for script in sorted((ROOT / "ui").glob("*.js")):
            self.assertNotIn("randomUUID()", script.read_text(encoding="utf-8").replace("crypto.randomUUID?.()", ""), script.name)

    def test_a_list_does_not_make_the_messages_read(self):
        """A telephone shows the members first; the messages behind them have not been seen."""
        self.assertIn('if (!$("chatBlank").checkVisibility()) return;', function_body(APP, "openLastChat"))
        self.assertIn('!$("timeline").checkVisibility()', function_body(APP, "markChatRead"))

    def test_what_is_asked_for_is_shown_and_not_its_list(self):
        for script, name in (("app", "openChat"), ("site", "openArticle"), ("schedule", "openPlan"), ("meets", "openMeet"),
                             ("meets", "visitMeet"), ("meets", "newMeet"), ("days", "drawMonth")):
            self.assertIn("showPart(", function_body((ROOT / "ui" / f"{script}.js").read_text(encoding="utf-8"), name), name)

    def test_the_way_back_is_not_inside_what_an_article_replaces(self):
        self.assertIn('document.querySelectorAll(".split")', (ROOT / "ui" / "hosted.js").read_text(encoding="utf-8"))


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
        self.assertIn('class="timeline" id="dayLetters"', section("memories"))


class MemoriesPageTests(unittest.TestCase):
    def script(self, name):
        source = (ROOT / "ui" / f"{name}.js").read_text(encoding="utf-8")
        self.assertLess(PAGE.index(f"/ui/{name}.js"), PAGE.index("/ui/app.js"))
        return source

    def test_every_element_the_scripts_use_is_on_the_page(self):
        for name in ("memories", "player", "finder", "review", "schedule", "subtitles", "front", "pictures", "meets"):
            used = set(re.findall(r'\$\("(\w+)"\)', self.script(name)))
            self.assertEqual({item for item in used if f'id="{item}"' not in PAGE}, set())

    def test_every_picture_a_script_asks_for_exists(self):
        scripts = APP + DAYS + "".join(
            map(self.script, ("memories", "player", "finder", "site", "settings", "guide", "qq", "pictures", "meets"))
        )
        used = set(re.findall(r'\bicon\("(\w+)"\)', scripts)) | set(re.findall(r'#i-(\w+)"/>', PAGE))
        used |= set(re.findall(r'\bplace\([^,]+, "(\w+)"', scripts))
        self.assertEqual({name for name in used if f'id="i-{name}"' not in PAGE}, set())

    def test_memories_show_messages_in_the_style_of_the_message_site(self):
        source = self.script("memories")
        for name in ("moreFavorites", "drawThen"):
            self.assertIn("letterNode(message, ", function_body(source, name))
        self.assertIn('class="timeline plain" id="thenLetters"', section("memories"))

    def test_reports_do_not_touch_the_look_of_the_messages(self):
        style = (ROOT / "ui" / "app.css").read_text(encoding="utf-8")
        part = style[style.index("/* Meet-and-greets"):style.index(".foot-pair {")]
        self.assertNotRegex(part, r"\.(?:letter|bubble|msg|timeline)\b")

    def test_the_heart_does_not_change_the_look_of_a_message(self):
        style = (ROOT / "ui" / "app.css").read_text(encoding="utf-8")
        rule = re.search(r"\.letter \.heart \{([^}]*)\}", style)[1]
        self.assertIn("opacity: 0", rule)

    def test_the_desktop_is_only_offered_where_it_can_be_changed(self):
        self.assertRegex(PAGE, r'id="viewerWallpaper"[^>]* hidden>')
        self.assertIn('hidden = message.type !== "photo"', function_body(APP, "openViewer"))
        body = function_body((ROOT / "ui" / "poster.js").read_text(encoding="utf-8"), "drawPosterChoices")
        self.assertIn('app.wallpaper.supported && poster.size === "desktop"', body)
        self.assertIn('$("posterUse").hidden = !direct', body)

    def test_the_colour_of_the_card_goes_with_the_group_of_the_member(self):
        card = (ROOT / "ui" / "card.js").read_text(encoding="utf-8")
        self.assertIn('$("card").dataset.world = member.service_id', function_body(card, "openCard"))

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

    def test_no_browser_extension_is_needed(self):
        for leftover in ("Chrome 扩展", "配对码", "pairing_code", "extension_"):
            self.assertNotIn(leftover, self.source)


class SettingsPageTests(unittest.TestCase):
    def test_every_element_the_scripts_use_is_on_the_page(self):
        for source in (SETTINGS, GUIDE):
            used = set(re.findall(r'(?:\$|\bon|\bsay|\btold)\("(\w+)"', source))
            used |= set(re.findall(r"^  (fold\w+|about\w+)", source, re.MULTILINE))
            self.assertEqual({name for name in used if f'id="{name}"' not in PAGE}, set())
        for name in ("settings", "guide"):
            self.assertLess(PAGE.index(f"/ui/{name}.js"), PAGE.index("/ui/app.js"))

    def test_there_are_only_five_pages_of_settings(self):
        tabs = re.search(r'data-tabs="settings".*?</nav>', PAGE, re.DOTALL)[0]
        self.assertEqual(
            re.findall(r'data-tab="(\w+)"', tabs), ["account", "receive", "translate", "forward", "app"]
        )
        # Every line on the left says how things are.
        for name in re.findall(r'<small id="(\w+)"', tabs):
            self.assertIn(f"{name}:", SETTINGS)

    def test_the_server_knows_every_address(self):
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        for path in set(re.findall(r'"(/api/[\w/.-]+)', SETTINGS + GUIDE + TOOLS)):
            self.assertIn(f'"{path}"', server)

    def test_a_key_or_token_is_never_kept_in_the_page(self):
        for name in ("messageToken", "telegramBotToken", "telegramConsoleBotToken"):
            self.assertIn(f'$("{name}").value = ""', SETTINGS)
            self.assertRegex(PAGE, rf'id="{name}" type="password"')
        self.assertNotIn("setItem(TELEGRAM_BOT_TOKEN_STORAGE", SETTINGS + TOOLS)
        self.assertNotIn("setItem(MESSAGE_TOKEN_STORAGE", SETTINGS + TOOLS)

    def test_the_guide_is_only_for_an_empty_program(self):
        body = function_body(GUIDE, "needsGuide")
        for name in ("GUIDE_STORAGE", "app.connected.length", "app.members.length"):
            self.assertIn(name, body)
        self.assertIn('id="guide" role="dialog"', PAGE)

    def test_the_introduction_comes_once_and_can_be_seen_again(self):
        tour = ui_file("tour.js")
        # Only somebody who starts from nothing gets it without asking, and not twice.
        self.assertIn('setItem(TOUR_STORAGE, "due")', function_body(GUIDE, "welcome"))
        for name, source in (("start", APP), ("closeOldData", ui_file("olddata.js"))):
            self.assertRegex(function_body(source, name), r"needsGuide\(\)\) welcome\(\);")
        self.assertIn("tourIfDue();", function_body(GUIDE, "finishGuide"))
        self.assertIn('=== "due"', function_body(tour, "tourIfDue"))
        self.assertIn('!== "chat"', function_body(tour, "tourOfChat"))
        self.assertIn("localStorage.setItem(TOUR_STORAGE", function_body(tour, "endTour"))
        self.assertIn('"cancel"', function_body(tour, "connectTour"))  # Esc leaves it out
        self.assertIn('id="openTour"', PAGE)
        self.assertIn('"新手教程"', ui_file("atlas.js"))
        # What it points at is there, and so are its symbols and pages.
        for name in re.findall(r'\$\("(\w+)"\)', tour) + re.findall(r'inPage\("\w+", "(\w+)"\)', tour):
            self.assertIn(f'id="{name}"', PAGE)
        for symbol in re.findall(r'icon: "(\w+)"', tour):
            self.assertIn(f'id="i-{symbol}"', PAGE)
        for page in re.findall(r'goTo\("(\w+)"\)', tour):
            self.assertIn(f'data-goto="{page}"', PAGE)
        self.assertGreater(tour.count("title:"), 8)

    def test_what_a_member_is_called_is_changed_from_the_card_and_the_settings(self):
        self.assertIn("drawCardCalls(member)", function_body(ui_file("card.js"), "openCard"))
        tools = function_body(ui_file("callnames.js"), "callsWithTools")
        self.assertIn("takeCall(member, entry)", tools)
        self.assertIn("newCall(member)", tools)
        self.assertIn("加叫法", function_body(ui_file("callnames.js"), "newCall"))
        self.assertIn('id="cardCalls"', PAGE)
        for name in ("callOpen", "wordOpen"):
            self.assertIn(f'id="{name}"', PAGE)
            self.assertIn(f'"{name}"', SETTINGS)
        self.assertIn("爱称看语境译", ui_file("glossary.js"))
        self.assertRegex(ui_file("finder.js"), "加成一位成员的叫法")
        # xxy leads somewhere without a subscription as well.
        self.assertIn("openBlogOf(name, service)", function_body(ui_file("finder.js"), "finderOthers"))

    def test_the_card_of_a_member_never_reaches_beyond_the_window(self):
        looks = ui_file("card.css")
        self.assertRegex(looks, r"\.member-card \{[^}]*max-height: 94dvh")
        self.assertRegex(looks, r"\.card-words \{[^}]*overflow-y: auto")
        self.assertRegex(looks, r"\.card-ways \{[^}]*position: sticky")

    def test_the_program_starts_light_and_pictures_stay_light(self):
        self.assertIn('|| "light"', function_body((ROOT / "ui" / "splash.js").read_text(encoding="utf-8"), "chosenLook"))
        colours = function_body((ROOT / "ui" / "review.js").read_text(encoding="utf-8"), "sheetColours")
        self.assertIn('root.dataset.look = "light"', colours)
        # What the studio saves is on white in both looks.
        self.assertIn("--msg-soft: #f7f7f7", re.search(r"#preview \{([^}]*)\}", STYLE)[1])

    def test_both_looks_and_both_groups_have_the_same_colours(self):
        def names(selector):
            block = STYLE[STYLE.index(selector):]
            return set(re.findall(r"(--[\w-]+):", block[: block.index("}")]))

        for world in ("nogizaka", "hinatazaka"):
            self.assertLessEqual(
                names(f'[data-world="{world}"] {{') - {"--glow"}, names(f'[data-look="dark"] [data-world="{world}"] {{')
            )
        self.assertEqual(
            names('[data-look="dark"] [data-world="nogizaka"] {'), names('[data-look="dark"] [data-world="hinatazaka"] {')
        )
        defined = set(re.findall(r"(--[\w-]+):", STYLE + PAGE)) | set(re.findall(r'"(--[\w-]+)"', APP + SITE + DAYS + WIDGETS))
        self.assertEqual(set(re.findall(r"var\((--[\w-]+)\)", STYLE)) - defined, set())


class ManagementPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = PAGE + TOOLS

    def test_the_page_reaches_the_edges_of_the_window(self):
        """Nothing of the colour of the group is seen around it, only in the bar at the left."""
        self.assertNotIn("--rim", STYLE)
        sheet = re.search(r"^\.sheet \{([^}]*)\}", STYLE, re.MULTILINE)[1]
        for word in ("margin", "border-radius", "box-shadow", "inset"):
            self.assertNotIn(word, sheet)
        self.assertRegex(STYLE, r"\.window-buttons \{[^}]*top: 0; right: 0;")

    def test_failure_and_delivery_management_uses_expected_apis(self):
        for path in (
            "/api/watch/failures?limit=100",
            "/api/watch/failures/retry",
            "/api/watch/failures/dismiss",
            "/api/telegram/deliveries?limit=100",
            "/api/telegram/deliveries/forget",
            "/api/telegram/deliveries/assume",
        ):
            self.assertIn(path, self.source)

    def test_sending_twice_is_always_asked_first(self):
        self.assertIn("可能已经收到这条消息", function_body(TOOLS, "renderFailureQueue"))
        self.assertIn("可能已经收到这条消息", function_body(TOOLS, "renderDeliveryLedger"))
        self.assertIn("if (ask && !await appConfirm(ask)) return;", TOOLS)

    def test_every_element_the_scripts_use_exists(self):
        ids = re.findall(r'\bid="([^"]+)"', PAGE)
        self.assertEqual(len(ids), len(set(ids)))
        used = set(re.findall(r'\$\("([\w-]+)"\)', APP))
        used |= set(re.findall(r'querySelector\("#([\w-]+)"\)', TOOLS))
        self.assertEqual(used - set(ids), set())
        icons = set(re.findall(r'(?:icon|toolButton)\("(\w+)"', APP))
        self.assertEqual({f"i-{name}" for name in icons} - set(ids), set())

    def test_a_backdrop_begins_as_the_program_would_show_it(self):
        script = (ROOT / "ui" / "backdrop.js").read_text(encoding="utf-8")
        usual = dict(re.findall(r"(\w+): (\d+)", re.search(r"BACKDROP_USUAL = \{(.*?)\}", script)[1]))
        self.assertEqual({name: int(value) for name, value in usual.items()}, {name: backdrops.SETTINGS[name][2] for name in usual})
        self.assertEqual(set(usual), set(backdrops.SETTINGS) - {"light"})
        for name in usual:
            self.assertRegex(PAGE, rf'type="range" name="{name}"')

    def test_the_penlight_of_every_member(self):
        script = (ROOT / "ui" / "penlight.js").read_text(encoding="utf-8")
        colours = set(re.findall(r"(\w+): \[\"#[0-9a-f]{6}\"", script))
        lists = dict(re.findall(r"  (\w+): `\n(.*?)`", script, re.DOTALL))
        found = {}
        for service, text in lists.items():
            for entry in text.strip().split(","):
                name, *own = entry.split()
                self.assertIn(len(own), (1, 2), entry)
                self.assertLessEqual(set(own), colours, entry)
                self.assertNotIn(name, found)
                found[name] = service
        self.assertLessEqual(set(MEMBER_PROFILES) | set(HINATAZAKA_NAMES), set(found))
        self.assertEqual({found[name] for name in MEMBER_PROFILES}, {"nogizaka"})

    def test_no_name_is_used_by_two_scripts(self):
        # They share one space; the second one would silently replace the first.
        used = {}
        for script in sorted((ROOT / "ui").glob("*.js")):
            for name in re.findall(r"^(?:async )?(?:function|const|let|class) (\w+)", script.read_text(encoding="utf-8"), re.MULTILINE):
                self.assertNotIn(name, used, f"{script.name} and {used.get(name)}")
                used[name] = script.name

    def test_every_function_that_is_called_exists(self):
        # A button that calls something else does nothing at all, and nobody hears of it.
        browser = set("""ArrayBuffer Blob ClipboardItem DataView Date Error Event FileReader Image IntersectionObserver
            Map MediaMetadata MouseEvent MutationObserver OfflineAudioContext Promise ResizeObserver Set String Uint8Array URL URLSearchParams
            createImageBitmap encodeURIComponent fetch getComputedStyle parseFloat requestAnimationFrame setTimeout""".split())
        words = {"get", "not", "brightness", "inset", "IMAGE_"}  # in texts and styles
        code = "\n".join(script.read_text(encoding="utf-8") for script in sorted((ROOT / "ui").glob("*.js")))
        defined = set(re.findall(r"(?:function\*?|const|let|class)\s+([A-Za-z_$][\w$]*)", code))
        bare = re.sub(r"/\*.*?\*/", "", code, flags=re.DOTALL)
        bare = re.sub(r'"(?:\\.|[^"\\\n])*"', '""', bare)
        defined |= set(re.findall(r"[({,\[]\s*([A-Za-z_$][\w$]*)(?=\s*(?:=[^=>]|[,)}\]:]))", bare))
        defined |= set(re.findall(r"([A-Za-z_$][\w$]*)\s*=>", bare))
        called = set(re.findall(r"(?<![.\w$?])([A-Za-z_$][\w$]*)\(", bare))
        self.assertEqual(called - defined - browser - words, set())

    def test_the_newer_scripts_only_use_what_exists(self):
        server = (ROOT / "server.py").read_text(encoding="utf-8")
        for name in ("splash", "folder", "card", "poster", "news", "wording", "glossary", "player"):
            source = (ROOT / "ui" / f"{name}.js").read_text(encoding="utf-8")
            for used in set(re.findall(r'(?:\$|getElementById)\("(\w+)"\)', source)) - {"cardSince"}:
                self.assertIn(f'id="{used}"', PAGE)
            for path in re.findall(r'["`](/api/[\w/.-]+)', source):
                found = f'"{path}"' in server or f'"{path.rpartition("/")[0]}/"' in server
                self.assertTrue(found, path)
            self.assertIn(f"/ui/{name}.js", PAGE)

    def test_every_navigation_target_has_a_page_or_tab(self):
        pages = set(re.findall(r'data-page="(\w+)"', PAGE))
        self.assertEqual(set(re.findall(r'data-goto="(\w+)"', PAGE)) - pages, set())
        for _, group, buttons in re.findall(
            r'<(\w+) [^>]*data-tabs="(\w+)"[^>]*>(.*?)</\1>', PAGE, re.DOTALL
        ):
            panels = re.findall(rf'data-tab-of="{group}" data-tab="(\w+)"', PAGE)
            self.assertEqual(sorted(re.findall(r'data-tab="(\w+)"', buttons)), sorted(panels))

    def test_nothing_falls_back_to_browser_dialogs(self):
        for source in (TOOLS, APP, DAYS, WIDGETS, SITE, SETTINGS, GUIDE, OLD_DATA):
            self.assertNotRegex(source, r"(?<![\w.])(?:window\.)?(?:alert|confirm|prompt)\(")

    def test_no_control_opens_a_popup_drawn_by_the_browser(self):
        studio = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        for page in (PAGE, studio):
            self.assertNotRegex(page, r'type="(?:date|time|datetime-local|month|week|color)"')
            self.assertNotIn("<datalist", page)

    def test_archived_text_is_never_inserted_as_markup(self):
        self.assertNotIn("innerHTML", APP + DAYS + WIDGETS + SITE + SETTINGS + GUIDE + OLD_DATA)


class BlogRssUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = PAGE + TOOLS

    def test_the_way_back_and_quiet_movement(self):
        way = ui_file("way.js")
        self.assertIn("event.button !== 3", way)
        self.assertIn('event.key !== "ArrowLeft"', way)
        self.assertIn("connectWay();", APP)
        for source in (APP, SITE):  # every change of place is noticed
            self.assertIn("noteWay();", source)
        motion = ui_file("motion.css")
        self.assertIn('href="/ui/motion.css"', PAGE)
        self.assertIn("prefers-reduced-motion: reduce", motion)
        self.assertIn("display .15s allow-discrete", motion)
        for name in ("card", "looks", "stage"):  # or the layout falls apart while a window fades away
            for rule in re.findall(r"\[open\] \{([^}]*)\}", ui_file(f"{name}.css")):
                self.assertNotIn("grid-template-columns", rule)

    def test_settings_are_found_and_menus_are_short(self):
        finder = ui_file("finder.js")
        self.assertIn('["设置", settings]', finder)
        names = set(re.findall(r'class="setting-name"[^>]*>([^<]+)<', PAGE)) | set(re.findall(r"<h2>([^<]+)</h2>", PAGE))
        words = re.search(r"const SETTING_WORDS = \{(.*?)\};", finder, re.DOTALL).group(1)
        for name in re.findall(r'(?:^|, |\n)\s*"?([^\s:",]+(?: Key)?)"?: "', words):
            self.assertIn(name, names)
        menu = re.search(r"function memberMenu\(member\) \{(.*?)\n\}", APP, re.DOTALL).group(1)
        self.assertLessEqual(menu.count("label:"), 6)
        self.assertIn('id="gatherPart"', PAGE)
        # The page with all functions names settings and symbols that are there.
        atlas = ui_file("atlas.js")
        for tab, name in re.findall(r'toSetting\("(\w+)", "([^"]+)"\)', atlas):
            self.assertIn(name, names)
            self.assertIn(f'data-tab-of="settings" data-tab="{tab}"', PAGE)
        for symbol in re.findall(r'^\s+\["(\w+)", "', atlas, re.MULTILINE):
            self.assertIn(f'id="i-{symbol}"', PAGE)

    def test_no_script_replaces_a_function_of_another(self):
        names = [
            name for path in (ROOT / "ui").glob("*.js")
            for name in re.findall(r"^(?:async )?function\*? (\w+)\(", path.read_text(encoding="utf-8"), re.MULTILINE)
        ]
        self.assertEqual(sorted({name for name in names if names.count(name) > 1}), [])

    def test_a_menu_never_hides_what_it_is_for(self):
        style = re.search(r"\n\.menu \{(.*?)\n\}", ui_file("widgets.css"), re.DOTALL).group(1)
        self.assertIn("max-height: calc(100vh - 12px)", style)
        self.assertIn("overflow-y: auto", style)
        self.assertNotIn("backdrop-filter", style)  # some graphics drivers draw it as one large box
        # A photo comes with what can be done to it first, also in a blog and on the first page.
        self.assertIn("if (shown) return photoMenu(shown);", function_body(APP, "describeTarget"))
        self.assertIn("{ shown: photos[position] }", SITE)
        self.assertRegex(function_body(APP, "photoMenu"), r"return \[\s*\.\.\.mediaMenu\(message\)")
        self.assertIn("if (onMedia) return [...media,", APP)
        # A click beside it only closes it, and every menu says what it belongs to.
        self.assertIn('for (const name of ["mousedown", "click", "dblclick"])', WIDGETS)
        for name in ("app.js", "player.js", "site.js"):
            self.assertNotIn("openMenu(", ui_file(name))

    def test_only_lists_can_be_scrolled(self):
        # scrollIntoView also moves what is merely hidden, and the whole window lies askew.
        self.assertIn("body, .sheet, .cover, .strip { overflow: clip; }", STYLE)
        self.assertNotRegex(STYLE, r"\n\.sheet \{[^}]*overflow: hidden")
        for name in ("loadTimeline", "openChat"):
            self.assertNotIn("scrollIntoView", function_body(APP, name))
        self.assertNotIn("scrollIntoView", ui_file("timeline.js"))

    def test_a_long_box_keeps_its_title_and_buttons_in_sight(self):
        self.assertRegex(STYLE, r"#dialog > form \{[^}]*max-height: calc\(100vh")
        self.assertRegex(STYLE, r"\.dialog #dialogBody \{[^}]*overflow-y: auto")
        self.assertIn('$("dialogBody").scrollTop = 0', APP)

    def test_the_news_have_symbols_that_exist(self):
        symbols = re.findall(r'^  \["(\w+)", "', ui_file("news.js"), re.MULTILINE)
        self.assertGreater(len(symbols), 3)
        for symbol in symbols:
            self.assertIn(f'id="i-{symbol}"', PAGE)

    def test_words_are_copied_the_same_way_everywhere(self):
        for path in (ROOT / "ui").glob("*.js"):
            if path.name != "widgets.js":
                self.assertNotIn("clipboard.writeText", path.read_text(encoding="utf-8"), path.name)

    def test_the_official_site_has_a_button_with_words(self):
        self.assertRegex(PAGE, r'id="openMessageSite"[^>]*><svg>.*?</svg>打开官网</button>')
        official = ui_file("official.js")
        self.assertEqual(set(re.findall(r'data-subscriptions="(\w+)"', PAGE)), {"nogizaka", "hinatazaka"})
        for kind in ("unpaid", "held", "paused", "ends", "trial", "over"):
            self.assertIn(f"{kind}:", official)

    def test_problems_are_told_in_plain_words(self):
        self.assertIn('tone === "error" ? plainWords(', APP)
        for source in (PAGE, TOOLS):
            for word in ("本地服务", "归档", "媒体文件"):
                self.assertNotIn(word, source)

    def test_blog_rss_management_is_in_the_settings(self):
        settings = section("settings")
        for name in ("siteEnabled", "siteMatrix", "siteServerChange", "sitePictures", "sitePng"):
            self.assertIn(f'id="{name}"', settings)
        self.assertIn('data-src="/blog-studio/"', section("studio"))
        for path in ("/api/blog/status", "/api/site/settings", "/api/site/try-server"):
            self.assertIn(path, SETTINGS)

    def test_nothing_is_read_from_what_is_not_there(self):
        """`a?.id === b.id && a.days` fails when neither of them has one; a report of a meeting could not be opened."""
        for script in sorted((ROOT / "ui").glob("*.js")):
            with self.subTest(script=script.name):
                self.assertNotRegex(script.read_text(encoding="utf-8"), r"\b(\w+)\?\.\w+ === \w+\.\w+ && \1\.\w")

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
            self.assertRegex(SITE, rf'["`]{name}["` ]')

    def test_nothing_of_a_blog_is_cut_off_in_the_studio(self):
        """The preview once ended after 840 pixels, and the picture after twelve photos."""
        styles = (BLOG_STUDIO / "styles.css").read_text(encoding="utf-8")
        card = styles[styles.index("\n.blog-card {"):]
        card = card[:card.index("}")]
        for name in ("max-height", "overflow", " height:"):
            self.assertNotIn(name, card)
        app = (BLOG_STUDIO / "app.js").read_text(encoding="utf-8")
        for page in (app, (BLOG_STUDIO / "drawing.js").read_text(encoding="utf-8")):
            self.assertIsNone(re.search(r"(images|photos|rows)\.slice\(0, \d", page))
        self.assertIn('request("/api/site/older"', app)  # the list goes on to the first blog
        self.assertIn('"/api/site/older"', SITE)

    def test_a_blog_is_shown_line_by_line_and_can_be_changed_in_both_places(self):
        index = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        for name in ("双语", "译文", "原文"):
            self.assertIn(name, index)
            self.assertIn(f'"{name}"', SITE)
        app = (BLOG_STUDIO / "app.js").read_text(encoding="utf-8")
        editing = (ROOT / "ui" / "editing.js").read_text(encoding="utf-8")
        for page in (app, editing):
            self.assertIn("/api/site/change", page)
            self.assertIn("contentEditable", page)

    def test_integrated_blog_studio_keeps_current_and_batch_png_export(self):
        index = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        app = (BLOG_STUDIO / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="downloadButton"', index)
        self.assertIn('id="pickButton"', index)
        # A member is chosen by name; addresses and keys are folded away.
        self.assertLess(index.index('id="memberChoice"'), index.index("<details"))
        for name in ("rssUrls", "apiKey", "model", "rubySize"):
            self.assertGreater(index.index(f'id="{name}"'), index.index("<details"))
        for page in (index, app):
            self.assertNotIn("抓取 RSS", page)
        self.assertIn('request("/api/blog/fetch-rss"', app)
        self.assertIn('request("/api/blog/translate"', app)

    def test_blog_studio_shows_the_official_photo_and_offers_both_groups(self):
        index = (BLOG_STUDIO / "index.html").read_text(encoding="utf-8")
        photo = (BLOG_STUDIO / "portrait.js").read_text(encoding="utf-8")
        self.assertLess(index.index('src="./portrait.js"'), index.index('src="./app.js"'))
        self.assertIn('id="portraitRow"', index)
        self.assertIn("/api/blog/portraits?", photo)
        self.assertIn("没找到当时的", photo)  # never passed off as the one of that time
        for name in ("乃木坂46", "日向坂46"):
            self.assertIn(f'<optgroup label="{name}"', index)
        self.assertIn('"做成长图"', SITE)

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
        self.assertNotIn('els.apiKey.addEventListener("input"', app)


if __name__ == "__main__":
    unittest.main()
