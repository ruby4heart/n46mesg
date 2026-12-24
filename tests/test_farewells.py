import unittest

from farewells import find_farewells, last_dates, leaving_in

NAMES = ["山口 陽世", "伊藤 理々杏", "吉田 綾乃クリスティー", "金村 美玖"]
CLOSING = (
    "いつも日向坂46を応援していただき、ありがとうございます。\n"
    "山口陽世のプロフィールページとブログを2026年9月30日(水)12:00にクローズさせていただくこととなりました。\n"
    "9月1日(火)12:00以降、山口陽世のプロフィールページはメンバー一覧ページには表示されなくなります。"
)


def news(entry_id, title, text, day):
    return {"entry_id": entry_id, "title": title, "text": text, "published_at": f"{day}T03:00:00Z"}


ANNOUNCED = news(
    "a", "山口陽世 卒業のお知らせ",
    "山口陽世ですが、先ほど本人のブログにて発表させていただいた通り、5月20日(水)発売の17thシングルの活動をもって"
    "日向坂46から卒業することになりました。", "2026-04-10",
)
CAMPAIGN = news(
    "b", "【日向坂46メッセージ】「今までありがとう！山口陽世卒業キャンペーン」の実施が決定！",
    "本人考案のレターテンプレートも公開！\n※山口陽世の新規購読は2026年8月22日(土)18:00をもって終了とさせていただきます。",
    "2026-08-16",
)
CLOSED = news("c", "山口陽世のプロフィールページとブログのクローズに関しまして", CLOSING, "2026-08-27")


class FarewellTests(unittest.TestCase):
    def test_who_is_leaving(self):
        for title, wanted in (
            ("伊藤理々杏 卒業のお知らせ", ["伊藤 理々杏"]),
            ("吉田綾乃クリスティーのブログクローズに関しまして", ["吉田 綾乃クリスティー"]),
            (CAMPAIGN["title"], ["山口 陽世"]),
            ("山口陽世 卒業セレモニー開催決定！", ["山口 陽世"]),
            ("過去の未実施個別握手会・卒業メンバーの欠席個別握手会オンライン振替イベント", []),
            ("金村美玖 1st写真集発売！卒業メンバーも登場", []),
            ("「金村美玖」が「卒業アルバム」に登場する番組に出演", []),
        ):
            with self.subTest(title):
                self.assertEqual(leaving_in(title, NAMES), wanted)

    def test_what_ends_when(self):
        self.assertEqual(last_dates(CLOSING, "2026-08-27"), {"blog": {"day": "2026-09-30", "time": "12:00"}})
        self.assertEqual(
            last_dates(CAMPAIGN["text"], "2026-08-16"), {"message": {"day": "2026-08-22", "time": "18:00"}}
        )
        self.assertEqual(last_dates(ANNOUNCED["text"], "2026-04-10"), {})  # that is when the single comes out
        self.assertEqual(
            last_dates("2026年10月31日(土)をもって乃木坂46を卒業いたします。", "2026-08-01"),
            {"last": {"day": "2026-10-31", "time": ""}},
        )
        self.assertEqual(
            last_dates("記事について、2026年9月18日(金)の正午を目処に作業を行い、クローズさせていただく", "2026-09-09"),
            {"blog": {"day": "2026-09-18", "time": "12:00"}},
        )

    def test_the_news_together(self):
        [member] = find_farewells([CLOSED, ANNOUNCED, CAMPAIGN], NAMES, "2026-09-01")
        self.assertEqual((member["name"], member["announced"], member["until"]), ("山口 陽世", "2026-04-10", "2026-09-30"))
        self.assertEqual(member["entry_id"], "c")
        self.assertEqual(set(member["dates"]), {"message", "blog"})

    def test_nobody_is_reminded_for_ever(self):
        everything = [ANNOUNCED, CAMPAIGN, CLOSED]
        self.assertEqual(len(find_farewells(everything, NAMES, "2026-09-30")), 1)
        self.assertEqual(find_farewells(everything, NAMES, "2026-10-01"), [])
        self.assertEqual(len(find_farewells([ANNOUNCED], NAMES, "2026-09-30")), 1)
        self.assertEqual(find_farewells([ANNOUNCED], NAMES, "2027-01-30"), [])


if __name__ == "__main__":
    unittest.main()
