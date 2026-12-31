import unittest

from answering.pairing import composed, lines_of, matched, pieces


ORIGINAL = """こんにちは🌙

今日はリハーサルでした！
楽しかった〜
みんなに会えるのが楽しみです

[IMAGE_1]

帰りにアイスを食べました🍦
3つも食べちゃった

[IMAGE_2]

またね"""

TRANSLATION = """大家好🌙

今天是彩排！
好开心～
好期待见到大家

[IMAGE_1]

回去的路上吃了冰淇淋🍦
居然吃了3个

[IMAGE_2]

下次见"""


class PairingTests(unittest.TestCase):
    def test_every_line_has_its_translation(self) -> None:
        self.assertEqual(
            dict(zip(lines_of(ORIGINAL), matched(ORIGINAL, TRANSLATION))),
            {
                "こんにちは🌙": "大家好🌙", "今日はリハーサルでした！": "今天是彩排！", "楽しかった〜": "好开心～",
                "みんなに会えるのが楽しみです": "好期待见到大家", "帰りにアイスを食べました🍦": "回去的路上吃了冰淇淋🍦",
                "3つも食べちゃった": "居然吃了3个", "またね": "下次见",
            },
        )

    def test_the_text_is_the_same_again(self) -> None:
        self.assertEqual(composed(ORIGINAL, matched(ORIGINAL, TRANSLATION)), TRANSLATION)
        self.assertEqual(composed(ORIGINAL, lines_of(ORIGINAL)), ORIGINAL)

    def test_two_lines_that_became_one(self) -> None:
        translation = TRANSLATION.replace("今天是彩排！\n好开心～\n", "今天是彩排！好开心～\n")
        lines = dict(zip(lines_of(ORIGINAL), matched(ORIGINAL, translation)))
        self.assertEqual(lines["今日はリハーサルでした！"] + lines["楽しかった〜"], "今天是彩排！好开心～")
        self.assertEqual(lines["みんなに会えるのが楽しみです"], "好期待见到大家")
        self.assertEqual(lines["帰りにアイスを食べました🍦"], "回去的路上吃了冰淇淋🍦")

    def test_one_line_that_became_two(self) -> None:
        translation = TRANSLATION.replace("回去的路上吃了冰淇淋🍦", "回去的路上\n吃了冰淇淋🍦")
        lines = dict(zip(lines_of(ORIGINAL), matched(ORIGINAL, translation)))
        self.assertEqual(lines["帰りにアイスを食べました🍦"], "回去的路上\n吃了冰淇淋🍦")
        self.assertEqual(lines["3つも食べちゃった"], "居然吃了3个")

    def test_lost_and_moved_pictures(self) -> None:
        without = TRANSLATION.replace("[IMAGE_1]\n\n", "")
        self.assertEqual(matched(ORIGINAL, without), matched(ORIGINAL, TRANSLATION))
        self.assertIn("[IMAGE_1]", composed(ORIGINAL, matched(ORIGINAL, without)))

    def test_nothing_gets_lost(self) -> None:
        original = "\n".join(f"{number}行目です" for number in range(1, 40))
        for translation in ("第1行", "\n".join(f"第{number}行" for number in range(1, 90)), "[IMAGE_9]\n第3行\n第4行", ""):
            lines = matched(original, translation)
            self.assertEqual(len(lines), 39)
            self.assertEqual("\n".join(filter(None, lines)), "\n".join(lines_of(translation)))

    def test_a_long_article_with_a_missing_line_in_the_middle(self) -> None:
        original = "\n".join(f"{number}番目の話をします🌷" if number % 3 else f"そして{number}曲目！" for number in range(1, 301))
        translated = [f"讲第{number}件事🌷" if number % 3 else f"然后是第{number}首！" for number in range(1, 301)]
        missing = [*translated[:150], *translated[151:]]
        lines = matched(original, "\n".join(missing))
        self.assertEqual([lines[150], lines[149], lines[151], lines[299]], ["", translated[149], translated[151], translated[299]])

    def test_an_empty_line_stays_where_it_was(self) -> None:
        self.assertEqual(composed("一\n\n二\n三", ["1", "", "3"]), "1\n\n3")
        self.assertEqual(composed("一\n\n二\n\n三", ["1", "", "3"]), "1\n\n3")
        self.assertEqual(composed("一\n二", ["1\n又", "2"]), "1\n又\n2")

    def test_pictures_in_the_middle_of_a_line(self) -> None:
        self.assertEqual(pieces("前[IMAGE_1]後\n"), ["前", "[IMAGE_1]", "後"])
        self.assertEqual(composed("前[IMAGE_1]後", ["A", "B"]), "A\n[IMAGE_1]\nB")


if __name__ == "__main__":
    unittest.main()
