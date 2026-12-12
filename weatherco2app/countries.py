"""日本語の国名と ISO 3166-1 alpha-3 コードの対応表。

World Bank API は国を alpha-3 コードで識別するため、ユーザーが入力した
日本語の国名をここで変換する。対応表にない国名は不正な入力として扱う。
"""

import pycountry

# 日本語の国名 -> ISO3 コード（別名・略称も同じコードに寄せている）
COUNTRY_TO_ISO3 = {
    "アフガニスタン": "AFG",
    "アルバニア": "ALB",
    "アルジェリア": "DZA",
    "アメリカ合衆国": "USA",
    "アメリカ": "USA",
    "アルゼンチン": "ARG",
    "オーストラリア": "AUS",
    "オーストリア": "AUT",
    "バングラデシュ": "BGD",
    "ベルギー": "BEL",
    "ブラジル": "BRA",
    "カナダ": "CAN",
    "チリ": "CHL",
    "中国": "CHN",
    "コロンビア": "COL",
    "チェコ": "CZE",
    "エジプト": "EGY",
    "フランス": "FRA",
    "ドイツ": "DEU",
    "インド": "IND",
    "インドネシア": "IDN",
    "イラン": "IRN",
    "イラク": "IRQ",
    "イスラエル": "ISR",
    "イタリア": "ITA",
    "ジャマイカ": "JAM",
    "日本": "JPN",
    "ヨルダン": "JOR",
    "カザフスタン": "KAZ",
    "ケニア": "KEN",
    "韓国": "KOR",
    "クウェート": "KWT",
    "ラトビア": "LVA",
    "レバノン": "LBN",
    "リビア": "LBY",
    "リトアニア": "LTU",
    "ルクセンブルク": "LUX",
    "メキシコ": "MEX",
    "モロッコ": "MAR",
    "モザンビーク": "MOZ",
    "オランダ": "NLD",
    "ニュージーランド": "NZL",
    "ノルウェー": "NOR",
    "パキスタン": "PAK",
    "パナマ": "PAN",
    "ペルー": "PER",
    "フィリピン": "PHL",
    "ポーランド": "POL",
    "ポルトガル": "PRT",
    "カタール": "QAT",
    "ルーマニア": "ROU",
    "ロシア": "RUS",
    "サウジアラビア": "SAU",
    "シンガポール": "SGP",
    "南アフリカ": "ZAF",
    "南アフリカ共和国": "ZAF",
    "スペイン": "ESP",
    "スリランカ": "LKA",
    "スウェーデン": "SWE",
    "スイス": "CHE",
    "シリア": "SYR",
    "台湾": "TWN",
    "タンザニア": "TZA",
    "タイ": "THA",
    "トルコ": "TUR",
    "ウガンダ": "UGA",
    "ウクライナ": "UKR",
    "アラブ首長国連邦": "ARE",
    "イギリス": "GBR",
    "ウルグアイ": "URY",
    "ベネズエラ": "VEN",
    "ベトナム": "VNM",
    "イエメン": "YEM",
    "ジンバブエ": "ZWE",
}


def to_iso3(japanese_country_name):
    """日本語の国名を ISO3 コードに変換する。未対応の国名なら None を返す。"""
    return COUNTRY_TO_ISO3.get(japanese_country_name)


def to_english_name(iso3_code):
    """ISO3 コードから英語の国名を取得する。見つからなければ ISO3 コードを返す。

    グラフのタイトルに使うため、日本語フォントが無い環境でも描画できる
    英語名を優先する。
    """
    country = pycountry.countries.get(alpha_3=iso3_code)
    return country.name if country else iso3_code
