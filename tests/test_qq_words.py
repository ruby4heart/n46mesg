"""Commands in QQ are read the way people write them."""

import unittest
from datetime import date

from nogizaka_downloader import DownloadError
from answering.words import in_words, members_wanted, understand

FRIDAY = date(2026, 12, 25)


class WordTests(unittest.TestCase):
    def read(self, text, today=FRIDAY):
        wish = understand(text, today)
        days = wish.first if wish.first == wish.last else f"{wish.first}~{wish.last}"
        return tuple(item for item in (wish.what, wish.name, days, wish.count, wish.needle, wish.number) if item)

    def check(self, table, today=FRIDAY):
        for text, expected in table.items():
            with self.subTest(text):
                self.assertEqual(self.read(text, today), expected)

    def test_the_members_a_chat_wants(self):
        for text, names in {
            "只看 山下 井上": "山下 井上", "只看山下、井上 和": "山下 井上 和", "只看": "", "只收　全部": "全部", "看看 山下": None, "最新 山下": None,
        }.items():
            with self.subTest(text):
                self.assertEqual(members_wanted(text), names)

    def test_what_is_wanted_in_any_order(self):
        self.check({
            "": (),
            "最新": ("messages",),
            "最新 山下美月 5": ("messages", "山下美月", 5),
            "五百城茉央 三条": ("messages", "五百城茉央", 3),
            "一ノ瀬 美空 今天": ("messages", "一ノ瀬 美空", "2026-12-25"),
            "昨天的照片": ("photo", "2026-12-24"),
            "最新的5张照片": ("photo", 5),
            "语音 山下 2": ("audio", "山下", 2),
            "博客": ("blog",),
            "今天的博客": ("blog", "2026-12-25"),
            "博客 井上和 12-24": ("blog", "井上和", "2026-12-24"),
            "最新博客 井上 3篇": ("blog", "井上", 3),
            "新闻 今天": ("news", "2026-12-25"),
            "山下": ("山下",),
            "5期生": ("5期生",),
            "搜索 圣诞 山下 12月": ("messages", "山下", "2026-12-01~2026-12-31", "圣诞"),
            "搜索 博客 圣诞 山下": ("blog", "山下", "圣诞"),
            "搜索 圣诞 博客 山下": ("blog", "山下", "圣诞"),
            "第2篇": ("pick", 2),
            "更多": ("more",), "成员": ("members",), "那年今天": ("years",), "帮助": ("help",),
        })

    def test_what_to_pack(self):
        self.check({
            "打包": ("pack",), "打包 井上和 12月": ("pack", "井上和", "2026-12-01~2026-12-31"),
            "井上 上个月 打包": ("pack", "井上", "2026-11-01~2026-11-30"), "打包下载 井上 2025年的照片": ("pack", "井上", "2025-01-01~2025-12-31"),
            "打包 第2篇": ("pack", 2), "打包 最新 井上": ("pack", "井上", 1), "打包 井上 3篇": ("pack", "井上", 3),
            "zip 井上 半年": ("pack", "井上", "2026-06-26~2026-12-25"), "打包 所有成员 今天": ("pack", "2026-12-25"),
            "打包 消息 井上 12月": ("drawn",), "搜索 打包": ("messages", "打包"),
        })
        for text, order in {"打包 全部 井上": "all", "打包 停止": "stop", "打包 最早 井上": "oldest", "打包 井上": ""}.items():
            with self.subTest(text):
                self.assertEqual(understand(text, FRIDAY).order, order)

    def test_the_last_months(self):
        self.check({text: ("messages", days) for text, days in {
            "最近一个月": "2026-11-26~2026-12-25", "近3个月": "2026-09-27~2026-12-25", "最近一年": "2025-12-26~2026-12-25",
            "这个月": "2026-12-01~2026-12-31", "3月": "2026-03-01~2026-03-31",
        }.items()})
        with self.assertRaises(DownloadError):
            understand("0个月", FRIDAY)

    def test_days(self):
        self.check({text: ("messages", day) for text, day in {
            "今天": "2026-12-25", "昨日": "2026-12-24", "前天": "2026-12-23", "大前天": "2026-12-22",
            "12-24": "2026-12-24", "12/24": "2026-12-24", "12.24": "2026-12-24", "12月24日": "2026-12-24",
            "24号": "2026-12-24", "31号": "2026-10-31", "20251224": "2025-12-24", "2025-12-24": "2025-12-24",
            "去年12月24日": "2025-12-24", "去年今天": "2025-12-25", "2-29": "2024-02-29",
            "12-30": "2025-12-30",  # has not been yet this year
            "周三": "2026-12-23", "周日": "2026-12-20", "上周五": "2026-12-18",
        }.items()})

    def test_longer_times(self):
        self.check({text: ("messages", days) for text, days in {
            "3天": "2026-12-23~2026-12-25", "最近7天": "2026-12-19~2026-12-25", "本周": "2026-12-21~2026-12-27",
            "上周": "2026-12-14~2026-12-20", "上个月": "2026-11-01~2026-11-30", "12月": "2026-12-01~2026-12-31",
            "2025年3月": "2025-03-01~2025-03-31", "2025-03": "2025-03-01~2025-03-31", "去年": "2025-01-01~2025-12-31",
            "12-20到12-24": "2026-12-20~2026-12-24", "12-24 ~ 12-20": "2026-12-20~2026-12-24",
        }.items()})

    def test_a_schedule_looks_ahead(self):
        self.check({text: ("schedule", days) for text, days in {
            "日程 明天": "2026-12-26", "日程 1-3": "2027-01-03", "日程 周一": "2026-12-28",
            "日程 3天": "2026-12-25~2026-12-27", "日程 3号": "2027-01-03", "行程 下周": "2026-12-28~2027-01-03",
        }.items()})

    def test_a_name_that_looks_like_a_time(self):
        self.check({"山下周三": ("messages", "山下", "2026-12-23"), "岩本 今天": ("messages", "岩本", "2026-12-25")})

    def test_the_first_ones_or_any(self):
        wish = lambda text: understand(text, date(2026, 12, 25))
        for text, order in {"博客 井上 最早": "oldest", "井上 第一篇": "oldest", "博客 随机": "any", "最新 山下": "", "博客 最早 3篇": "oldest"}.items():
            with self.subTest(text):
                self.assertEqual(wish(text).order, order)
        self.assertEqual((wish("博客 井上 拼图").photos, wish("博客 井上 原图").photos, wish("博客 井上").photos), ("sheet", "each", ""))
        self.assertEqual((wish("博客 井上 拼图").name, wish("译文").what, wish("原图").what), ("井上", "translation", "each"))

    def test_around_new_year(self):
        january = date(2027, 1, 2)
        self.check({
            "12-24": ("messages", "2026-12-24"), "昨天": ("messages", "2027-01-01"),
            "上个月": ("messages", "2026-12-01~2026-12-31"),
        }, january)
        self.assertEqual(in_words("2026-12-24", "2026-12-24", january), "2026年12月24日")

    def test_days_that_do_not_exist(self):
        for text in ("2-30", "13-1", "2025-2-29", "32号", "0天"):
            with self.subTest(text), self.assertRaisesRegex(DownloadError, "没有“"):
                understand(text, FRIDAY)
        with self.assertRaises(DownloadError):
            understand("搜索", FRIDAY)

    def test_days_are_told_in_words(self):
        for days, words in {
            ("2026-12-25", "2026-12-25"): "今天（12月25日）", ("2026-12-01", "2026-12-31"): "12月",
            ("2025-01-01", "2025-12-31"): "2025年", ("2026-12-20", "2026-12-24"): "12月20日到12月24日", ("", ""): "",
        }.items():
            self.assertEqual(in_words(*days, FRIDAY), words)


if __name__ == "__main__":
    unittest.main()
