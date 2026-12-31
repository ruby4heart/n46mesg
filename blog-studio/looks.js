/* The looks of the long pictures: the colours of the members, and the reading written above
   some words.  Without anything of the page itself. */

const themes = {
  official: {
    layout: "official",
    memberAccent: true,
    bg: "#ffffff",
    ink: "#3f4350",
    muted: "#8f93a3",
    accent: "#b447c8",
    accent2: "#7f2aa5",
    line: "#b447c8",
    soft: "#f7f5f8"
  },
  violet: {
    bg: "#fffdf9",
    ink: "#24232d",
    muted: "#74707c",
    accent: "#6e4aa8",
    accent2: "#cf5e7d",
    line: "#c9953a",
    soft: "#f4edf8"
  },
  sakura: {
    bg: "#fffafa",
    ink: "#2d2530",
    muted: "#7b6f77",
    accent: "#cf5e7d",
    accent2: "#18847d",
    line: "#d9a255",
    soft: "#fff0f4"
  },
  ink: {
    bg: "#fcfbf7",
    ink: "#202029",
    muted: "#64616a",
    accent: "#202029",
    accent2: "#6e4aa8",
    line: "#18847d",
    soft: "#eeeeea"
  }
};

const memberPalettes = [
  { accent: "#b447c8", accent2: "#7f2aa5", soft: "#f8f1fb", line: "#b447c8" },
  { accent: "#8e67d7", accent2: "#a84bb8", soft: "#f3effd", line: "#8e67d7" },
  { accent: "#d05b89", accent2: "#a342b3", soft: "#fff1f6", line: "#d05b89" },
  { accent: "#2b9d94", accent2: "#7f2aa5", soft: "#eef8f7", line: "#2b9d94" },
  { accent: "#c28a2c", accent2: "#9b4ec1", soft: "#fff8ea", line: "#c28a2c" },
  { accent: "#4d78c7", accent2: "#a342b3", soft: "#eef4ff", line: "#4d78c7" }
];

const penlightColors = {
  "白": "#ffffff",
  "オレンジ": "#f28a24",
  "青": "#2f66d8",
  "黄": "#f4d23a",
  "紫": "#7f2aa5",
  "紫色": "#7f2aa5",
  "緑": "#22a65d",
  "ピンク": "#f06aa7",
  "赤": "#df3f45",
  "水色": "#5bc8ee",
  "黄緑": "#9bd84a",
  "ターコイズ": "#28bfc3"
};

const memberProfiles = [
  ["伊藤理々杏", "Ito Riria", "紫", "赤"],
  ["岩本蓮加", "Iwamoto Renka", "赤", "ピンク"],
  ["梅澤美波", "Umezawa Minami", "青", "水色"],
  ["吉田綾乃クリスティー", "Yoshida Ayano Christie", "ピンク", "紫"],
  ["遠藤さくら", "Endo Sakura", "ピンク", "白"],
  ["賀喜遥香", "Kaki Haruka", "オレンジ", "緑"],
  ["金川紗耶", "Kanagawa Saya", "水色", "赤"],
  ["黒見明香", "Kuromi Haruka", "紫", "緑"],
  ["柴田柚菜", "Shibata Yuna", "青", "黄緑"],
  ["田村真佑", "Tamura Mayu", "紫", "水色"],
  ["筒井あやめ", "Tsutsui Ayame", "紫", "紫色"],
  ["林瑠奈", "Hayashi Runa", "ピンク", "ピンク"],
  ["弓木奈於", "Yumiki Nao", "赤", "黄緑"],
  ["五百城茉央", "Ioki Mao", "ターコイズ", "青"],
  ["池田瑛紗", "Ikeda Teresa", "緑", "白"],
  ["一ノ瀬美空", "Ichinose Miku", "水色", "水色"],
  ["井上和", "Inoue Nagi", "赤", "白"],
  ["岡本姫奈", "Okamoto Hina", "紫", "青"],
  ["小川彩", "Ogawa Aya", "白", "白"],
  ["奥田いろは", "Okuda Iroha", "黄緑", "ピンク"],
  ["川﨑桜", "Kawasaki Sakura", "ピンク", "緑"],
  ["菅原咲月", "Sugawara Satsuki", "ピンク", "水色"],
  ["冨里奈央", "Tomisato Nao", "ターコイズ", "ターコイズ"],
  ["中西アルノ", "Nakanishi Aruno", "水色", "ターコイズ"],
  ["愛宕心響", "Atago Kokone", "ピンク", "青"],
  ["大越ひなの", "Okoshi Hinano", "白", "黄"],
  ["小津玲奈", "Ozu Reina", "紫", "ターコイズ"],
  ["川端晃菜", "Kawabata Hina", "水色", "緑"],
  ["海邉朱莉", "Kaibe Akari", "青", "赤"],
  ["鈴木佑捺", "Suzuki Yuna", "水色", "白"],
  ["瀬戸口心月", "Setoguchi Mitsuki", "青", "黄"],
  ["長嶋凛桜", "Nagashima Rio", "ピンク", "オレンジ"],
  ["増田三莉音", "Masuda Mirine", "青", "青"],
  ["森平麗心", "Morihira Urumi", "黄", "黄"],
  ["矢田萌華", "Yada Moeka", "白", "紫"]
].map(([name, roman, colorA, colorB]) => ({
  name,
  key: normalizeMemberName(name),
  roman,
  colorNames: [colorA, colorB],
  colors: [penlightColors[colorA], penlightColors[colorB]]
}));

const rubyDictionary = [
  ["リアルミーグリ", "real meet"],
  ["バースデーライブ", "birthday live"],
  ["東京ドーム", "tokyo dome"],
  ["サウナハット", "sauna hat"],
  ["イベント", "event"],
  ["ライブ", "live"],
  ["タイプ", "type"],
  ["サウナ", "sauna"],
  ["ハット", "hat"],
  ["ゲット", "get"],
  ["パック", "pack"],
  ["ドーム", "dome"]
].sort((a, b) => b[0].length - a[0].length);

function themeForPost(baseTheme, member, profile = findMemberProfile(member)) {
  if (!baseTheme.memberAccent) return baseTheme;
  if (profile?.colors?.length === 2) {
    const [memberA, memberB] = profile.colors;
    const textAccent = readableAccent(memberA, memberB, baseTheme.accent);
    const textAccent2 = readableAccent(memberB, memberA, baseTheme.accent2);
    return {
      ...baseTheme,
      accent: textAccent,
      accent2: textAccent2,
      line: textAccent,
      soft: blendHex(memberA, memberB, 0.5, 0.06),
      memberA,
      memberB
    };
  }

  const palette = memberPalettes[stableHash(member) % memberPalettes.length];
  return { ...baseTheme, ...palette, memberA: palette.accent, memberB: palette.accent2 };
}

function readableAccent(primary, secondary, fallback) {
  if (relativeLuminance(primary) < 0.78) return primary;
  if (relativeLuminance(secondary) < 0.78) return secondary;
  return fallback;
}

function relativeLuminance(hex) {
  const { red, green, blue } = hexToRgb(hex);
  const transform = (value) => {
    const channel = value / 255;
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * transform(red) + 0.7152 * transform(green) + 0.0722 * transform(blue);
}

function memberInitials(member) {
  const compact = String(member || "46").replace(/\s+/g, "");
  if (!compact) return "46";
  return Array.from(compact).slice(0, 2).join("");
}

function stableHash(value) {
  let hash = 0;
  const text = String(value || "");
  for (let index = 0; index < text.length; index += 1) {
    hash = (hash * 31 + text.charCodeAt(index)) >>> 0;
  }
  return hash;
}

function findMemberProfile(member) {
  const key = normalizeMemberName(member);
  return memberProfiles.find((profile) => profile.key === key || key.includes(profile.key) || profile.key.includes(key));
}

function normalizeMemberName(value) {
  return String(value || "")
    .replace(/\s+/g, "")
    .replace(/髙/g, "高")
    .replace(/﨑/g, "崎")
    .replace(/ヶ/g, "ケ")
    .trim();
}

function hexToRgba(hex, alpha) {
  const normalized = String(hex || "#000000").replace("#", "");
  const full = normalized.length === 3
    ? normalized.split("").map((char) => char + char).join("")
    : normalized.padEnd(6, "0").slice(0, 6);
  const value = parseInt(full, 16);
  const red = (value >> 16) & 255;
  const green = (value >> 8) & 255;
  const blue = value & 255;
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

function blendHex(colorA, colorB, ratio = 0.5, alpha = 1) {
  const a = hexToRgb(colorA);
  const b = hexToRgb(colorB);
  const red = Math.round(a.red * (1 - ratio) + b.red * ratio);
  const green = Math.round(a.green * (1 - ratio) + b.green * ratio);
  const blue = Math.round(a.blue * (1 - ratio) + b.blue * ratio);
  return `rgba(${red}, ${green}, ${blue}, ${alpha})`;
}

function hexToRgb(hex) {
  const normalized = String(hex || "#000000").replace("#", "");
  const full = normalized.length === 3
    ? normalized.split("").map((char) => char + char).join("")
    : normalized.padEnd(6, "0").slice(0, 6);
  const value = parseInt(full, 16);
  return {
    red: (value >> 16) & 255,
    green: (value >> 8) & 255,
    blue: value & 255
  };
}

function findRubyEntry(text, index) {
  return rubyDictionary.find(([word]) => text.startsWith(word, index));
}

function rubyMatches(text) {
  const value = String(text || "");
  const matches = [];
  let index = 0;
  while (index < value.length) {
    const found = findRubyEntry(value, index);
    if (found) {
      matches.push({ word: found[0], ruby: found[1], index });
      index += found[0].length;
    } else {
      index += 1;
    }
  }
  return matches;
}
