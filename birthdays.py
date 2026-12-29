"""Birthdays of the current members, as published on their official profiles.

Only month and day; the lists are from December 2026.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from answering.basics import plain_name


_DAYS = {
    "nogizaka": """
        0112田村真佑 0114川端晃菜 0119黒見明香 0127矢田萌華 0202岩本蓮加 0203弓木奈於 0214海邉朱莉
        0217井上和 0303柴田柚菜 0317中西アルノ 0417小津玲奈 0417川﨑桜 0512池田瑛紗 0518鈴木佑捺
        0524一ノ瀬美空 0525長嶋凛桜 0608筒井あやめ 0627小川彩 0716瀬戸口心月 0729五百城茉央
        0808賀喜遥香 0820奥田いろは 0917愛宕心響 0918冨里奈央 1002林瑠奈 1003遠藤さくら
        1005森平麗心 1008伊藤理々杏 1031菅原咲月 1031金川紗耶 1101増田三莉音 1201大越ひなの
        1217岡本姫奈
    """,
    "hinatazaka": """
        0115清水理央 0123蔵盛妃那乃 0207渡辺莉奈 0214正源司陽子 0220竹内希来里 0223森本茉莉
        0314坂井新奈 0327鶴崎仁香 0409平岡海月 0412上村ひなの 0505大野愛実 0520山下葉留花
        0608松尾桜 0731平尾帆夏 0801高井俐香 0806石塚瑶季 0807藤嶌果歩 0907小坂菜緒 0910佐藤優羽
        0910金村美玖 0927髙橋未来虹 1003小西夏菜実 1207大田美月 1226下田衣珠季 1226片山紗希
        1231宮地すみれ
    """,
}

BIRTHDAYS = {
    service: [(int(entry[:2]), int(entry[2:4]), entry[4:]) for entry in days.split()]
    for service, days in _DAYS.items()
}


def next_birthdays(service: str, today: date, names: dict[int, str]) -> list[dict[str, Any]]:
    """The next birthday of every member, the soonest first; `names` are the own members."""
    own = {plain_name(name): group for group, name in names.items()}
    found = []
    for month, day, name in BIRTHDAYS.get(service, []):
        # Nobody was born on 29 February, so the day exists in every year.
        when = date(today.year, month, day)
        if when < today:
            when = when.replace(year=today.year + 1)
        found.append(
            {
                "name": name,
                "day": when.isoformat(),
                "in_days": (when - today).days,
                "group_id": own.get(plain_name(name), 0),
            }
        )
    return sorted(found, key=lambda item: (item["in_days"], not item["group_id"]))
