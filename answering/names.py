"""Names that stay the way they are when a text is translated.

A translation service likes to put 『シンクロニシティ』 or 乃木坂工事中 into Chinese, or
writes 遠藤 as 远藤.  So the names that are in a text are pointed out to it, and its
answer is looked through for them.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Iterable

from .basics import same_letters

# Stays as it is wherever it is written.  The names of members, and whatever is in the
# official schedule and the news, the program adds by itself.
NAMES = (
    "乃木坂46", "日向坂46", "櫻坂46", "欅坂46", "青葉坂46", "けやき坂46", "吉本坂46", "僕が見たかった青空",
    "乃木坂工事中", "乃木坂って、どこ?", "乃木坂スター誕生!", "超・乃木坂スター誕生!", "新・乃木坂スター誕生!",
    "乃木坂46時間TV", "乃木坂あそぶだけ", "乃木坂配信中", "のぎ動画", "のぎおび", "のぎえいご",
    "乃木坂46のオールナイトニッポン", "乃木坂46の「の」", "乃木坂46の乃木坂に相談だ", "オールナイトニッポンX", "オールナイトニッポン",
    "らじらー!サンデー", "らじらー!サタデー", "レコメン!", "沈黙の金曜日", "東京パソコンクラブ", "猫舌SHOWROOM",
    "日向坂で会いましょう", "ひなあい", "日向坂になりましょう", "日向坂46の「ひ」", "ひなたなざか", "日向坂46時間TV",
    "日向坂46のほっとひといき!", "日向坂高校放送部", "HINABINGO!", "ひなこい", "ひなリハ", "NOGIBINGO!", "のぎ天",
    "そこ曲がったら、櫻坂?", "そこさく", "ラヴィット!", "ミュージックステーション", "CDTVライブ!ライブ!", "NHK紅白歌合戦", "紅白歌合戦",
    "日本レコード大賞", "ベストアーティスト", "FNS歌謡祭", "ヒルナンデス!", "ノンストップ!", "ポケモンとどこいく!?", "王様のブランチ",
    "真夏の全国ツアー", "バースデーライブ", "BIRTHDAY LIVE", "アンダーライブ", "ひな誕祭", "ひなたフェス", "ひなくり", "W-KEYAKI FES.",
    "三坂道合同新規メンバー募集オーディション", "乃木のの", "三番目の風", "ガールズルール",
)
# Songs may be ordinary words, such as 歩道橋, so they only count between quotation marks.
TITLES = (
    "ぐるぐるカーテン", "おいでシャンプー", "走れ!Bicycle", "制服のマネキン", "君の名は希望", "バレッタ", "気づいたら片想い", "夏のFree&Easy",
    "何度目の青空か?", "命は美しい", "太陽ノック", "今、話したい誰かがいる", "ハルジオンが咲く頃", "裸足でSummer", "サヨナラの意味",
    "インフルエンサー", "逃げ水", "いつかできるから今日できる", "シンクロニシティ", "ジコチューで行こう!", "帰り道は遠回りしたくなる",
    "Sing Out!", "夜明けまで強がらなくてもいい", "しあわせの保護色", "僕は僕を好きになる", "ごめんねFingers crossed", "君に叱られた",
    "Actually...", "好きというのはロックだぜ!", "ここにはないもの", "人は夢を二度見る", "おひとりさま天国", "Monopoly", "チャンスは平等",
    "チートデイ", "歩道橋", "ネーブルオレンジ", "Same numbers", "ビリヤニ", "最後に階段を駆け上がったのはいつだ?", "是非に及ばず", "君ロス",
    "きっかけ", "シークレットグラフィティー", "他の星から", "悲しみの忘れ方", "ひと夏の長さより…", "全部 夢のまま", "絶望の一秒前", "バンドエイド剥がすような別れ方",
    "キュン", "ドレミソラシド", "こんなに好きになっちゃっていいの?", "ソンナコトナイヨ", "君しか勝たん", "ってか", "僕なんか", "月と星が踊るMidnight",
    "One choice", "Am I ready?", "君はハニーデュー", "絶対的第六感", "卒業写真だけが知ってる", "Love yourself!", "お願いバッハ!", "クリフハンガー",
    "Kind of love", "イチャイチャ虫", "アーカイブ", "誰よりも高く跳べ!", "ハッピーオーラ", "JOYFUL LOVE", "青春の馬", "アザトカワイイ", "ひらがなけやき",
)
# What fans say, and how it is usually put; only where it is meant that way.
FAN_WORDS = {
    "オンラインミート&グリート": "咪咕力", "ミート&グリート": "咪咕力", "ミーグリ": "咪咕力", "推しメン": "推", "神推し": "神推", "箱推し": "箱推",
    "生写真": "生写", "センター": "center", "アンダー": "Under", "表題曲": "表题曲", "カップリング": "c/w 曲", "選抜": "选拔", "卒コン": "毕业演唱会",
    "座長": "座长", "千秋楽": "千秋乐", "ゲネプロ": "总彩排", "影ナレ": "开演前的场内广播", "円盤": "BD/DVD", "ペンライト": "应援棒",
    "サイリウム": "荧光棒", "ロケ": "外景拍摄", "おひさま": "おひさま（日向坂46 粉丝的名字；说的是太阳时才译成太阳）", "工事中": "工事中（指节目《乃木坂工事中》时照抄）",
}
AFTER_A_NAME = r"(?=さん|ちゃん|くん|先輩|さま|様|キャプテン)"
OPEN, CLOSE = "「『“\"", "」』”\""
KANJI = re.compile("[㐀-鿿]")
QUOTED = re.compile(r"[「『]([^「」『』\n]{2,40})[」』]")


def _plain(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


@lru_cache(maxsize=4)
def _finder(names: tuple[str, ...]) -> re.Pattern[str]:
    """Finds the longest name first; 「X」 in the list is only found between quotation marks."""
    def pattern(name: str) -> str:
        return r"\s*".join(
            {"!": "[!！]", "?": "[?？]", "&": "[&＆]"}.get(letter) or re.escape(letter)
            for letter in unicodedata.normalize("NFKC", "".join(name.split()))
        )

    anywhere, quoted = set(NAMES), set(TITLES)
    for name in names:
        if name.startswith("「"):
            quoted.add(name.strip("「」"))
        elif len("".join(name.split())) > 1:
            anywhere.add(name)
    # 賀喜 遥香 is also 賀喜さん and 遥香ちゃん.
    halves = {half for name in anywhere if len(name.split()) == 2 and KANJI.match(name) for half in name.split()}

    def one_of(found: Iterable[str]) -> str:
        return "|".join(pattern(name) for name in sorted(found, key=lambda name: (-len(name), name))) or "(?!)"

    return re.compile(
        f"(?<=[{OPEN}])(?:{one_of(quoted)})(?=[{CLOSE}])|(?:{one_of(anywhere)})|(?:{one_of(halves)}){AFTER_A_NAME}"
    )


def names_in(text: str, more: Iterable[str] = (), words: dict[str, str] | None = None) -> list[str]:
    """The names in a text as they are written there, without those the user has a word of their own for."""
    found = dict.fromkeys(match[0].strip() for match in _finder(tuple(more)).finditer(text))
    own = [word for word in words or {} if word in text]
    return [name for name in found if not any(word in name for word in own)]


def mended(names: Iterable[str], translation: str) -> str:
    """Names that only came back in simplified characters are put right again."""
    for name in names:
        if len(name) < 2:
            continue  # 桜 may as well be the tree
        simple, wanted = same_letters(translation), same_letters("".join(name.split()))
        place = simple.find(wanted)
        while place >= 0:
            translation = translation[:place] + "".join(name.split()) + translation[place + len(wanted):]
            place = simple.find(wanted, place + len(wanted))
    return translation


def lost(names: Iterable[str], translation: str) -> list[str]:
    """Names of the original that are not in the translation any more."""
    written = _plain(translation).casefold()
    return [name for name in names if _plain(name).casefold() not in written]


def fan_words_in(text: str, names: Iterable[str]) -> dict[str, str]:
    for name in names:
        text = text.replace(name, " ")
    return {word: meaning for word, meaning in FAN_WORDS.items() if word in text}


def titles_in(text: str) -> list[str]:
    """What is between quotation marks in a headline, the way it goes into the list of names."""
    return [f"「{title.strip()}」" for title in QUOTED.findall(text) if title.strip()]
