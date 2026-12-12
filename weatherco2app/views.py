import base64
import csv
import logging
import time
import urllib.parse
from io import BytesIO

import matplotlib

matplotlib.use("Agg")  # GUI のない環境で描画するため、先にバックエンドを設定する

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
from django.contrib import messages  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.http import HttpResponse  # noqa: E402
from django.shortcuts import redirect, render  # noqa: E402
from matplotlib import font_manager  # noqa: E402

from .countries import COUNTRY_GROUPS, to_english_name, to_iso3  # noqa: E402

logger = logging.getLogger(__name__)

# World Bank の CO₂ 排出量指標（単位: Mt CO₂e）
WORLD_BANK_INDICATOR = "EN.GHG.CO2.MT.CE.AR5"
WORLD_BANK_API = "https://api.worldbank.org/v2/country/{iso3}/indicator/{indicator}"

# World Bank が提供するデータの範囲。フォームの min/max と揃えている。
MIN_YEAR = 1960
MAX_YEAR = 2024

NO_DATA = "No data"

# Heroku のルーターは 30 秒で応答がないと、アプリの処理を待たずに H12 を返す。
# そうなると Django のエラー画面にすら到達できず、利用者には Heroku の
# "Application error" が表示される。World Bank API は時折ハングするため、
# API 呼び出し全体を 30 秒より十分短い時間で必ず打ち切る。
HEROKU_ROUTER_LIMIT = 30.0  # 秒（変更不可。下の予算はこれより小さくすること）
API_TIME_BUDGET = 15.0  # 秒。接続・読み取り・再試行・待機をすべて含む合計
CONNECT_TIMEOUT = 5.0  # 秒
MAX_ATTEMPTS = 3
MIN_ATTEMPT_SECONDS = 1.0  # これ未満しか残っていなければ、もう試行しない
BACKOFF_SECONDS = 1.0
RETRY_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def _set_font():
    """日本語を含むフォントがあれば使う。無ければデフォルトにフォールバックする。"""
    font_paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/app/.fonts/NotoSansCJK-Regular.ttc",  # Heroku 環境用
    ]

    for font_path in font_paths:
        try:
            font_prop = font_manager.FontProperties(fname=font_path)
            plt.rcParams["font.family"] = font_prop.get_name()
            logger.info("Font set to: %s", font_prop.get_name())
            return
        except Exception:
            logger.debug("Failed to set font: %s", font_path, exc_info=True)

    logger.info("No bundled font found; falling back to the default sans-serif font")
    plt.rcParams["font.family"] = "sans-serif"


_set_font()


def _build_session():
    """World Bank API 用の HTTP セッションを作る。

    再試行は urllib3 の Retry ではなく ``_get_within_budget`` で行う。
    Retry は「合計で何秒まで」を指定できず、Heroku の 30 秒制限を
    超えてしまうため。
    """
    return requests.Session()


def _get_within_budget(session, url, params):
    """``API_TIME_BUDGET`` 秒を超えない範囲で GET を再試行する。

    残り時間をそのまま読み取りタイムアウトに割り当てるので、
    上流がハングしても予算を超えて待ち続けることはない。
    予算内に成功しなければ、最後に起きたエラーを送出する。
    """
    deadline = time.monotonic() + API_TIME_BUDGET
    last_error = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        remaining = deadline - time.monotonic()
        if remaining < MIN_ATTEMPT_SECONDS:
            break

        try:
            response = session.get(
                url,
                params=params,
                timeout=(min(CONNECT_TIMEOUT, remaining), remaining),
            )
        except requests.exceptions.RequestException as exc:
            last_error = exc
        else:
            if response.status_code not in RETRY_STATUS_CODES:
                response.raise_for_status()
                return response
            last_error = requests.exceptions.HTTPError(
                f"World Bank API returned {response.status_code}", response=response
            )

        if attempt < MAX_ATTEMPTS:
            time.sleep(min(BACKOFF_SECONDS * attempt, max(0.0, deadline - time.monotonic())))

    raise last_error or requests.exceptions.Timeout(
        "World Bank API did not respond within the time budget"
    )


def _cache_key(iso3_code):
    """キャッシュキー。保存形式を変えたら ``v2`` を上げて古い値を無効化する。"""
    return f"co2:v2:{iso3_code}"


def _fetch_all_years(iso3_code):
    """その国の全期間を取得し、``{年: 排出量}`` で返す。

    利用者が指定した期間ではなく常に全期間を取りに行くのは、同じ国を
    別の期間で検索したときにキャッシュを使い回せるようにするため。
    返るのは最大でも 1 年 1 件なので、期間を絞る場合と速度はほぼ変わらない。
    """
    api_url = WORLD_BANK_API.format(iso3=iso3_code, indicator=WORLD_BANK_INDICATOR)
    params = {
        "date": f"{MIN_YEAR}:{MAX_YEAR}",
        "format": "json",
        "per_page": 500,
    }

    session = _build_session()
    try:
        payload = _get_within_budget(session, api_url, params).json()
    finally:
        session.close()

    by_year = {}
    if payload and len(payload) > 1 and payload[1]:
        for item in payload[1]:
            year = item.get("date")
            if not year:
                continue
            value = item.get("value")
            by_year[int(year)] = value if value is not None else NO_DATA
    return by_year


def load_country_data(iso3_code, force=False):
    """国の全期間データをキャッシュ優先で返す。``warm_cache`` からも使う。

    取得に失敗した場合はキャッシュに保存しない（一時的な障害を長時間
    保持してしまうと、API が復旧しても画面が直らなくなるため）。
    """
    key = _cache_key(iso3_code)
    if not force:
        cached = cache.get(key)
        if cached is not None:
            logger.info("Cache hit: %s", key)
            return cached

    by_year = _fetch_all_years(iso3_code)
    # ここに到達するのは取得に成功したときだけ。失敗時は上で例外が送出される。
    cache.set(key, by_year)
    return by_year


def fetch_co2_data(iso3_code, start_year, end_year):
    """指定期間の CO₂ 排出量を年の昇順で返す。

    データが無い年も ``NO_DATA`` で埋めて、指定期間が途切れないようにする。
    """
    by_year = load_country_data(iso3_code)
    return [
        {"year": year, "co2_emission": by_year.get(year, NO_DATA)}
        for year in range(start_year, end_year + 1)
    ]


def build_graph(co2_data, title):
    """CO₂ 排出量の棒グラフを描画し、Base64 エンコードした PNG を返す。"""
    if not co2_data:
        return None

    years = [item["year"] for item in co2_data]
    # 欠損年を 0 として描くと「排出量ゼロ」に見えてしまうため NaN にして棒を描かない
    emissions = [
        item["co2_emission"] if isinstance(item["co2_emission"], (int, float)) else float("nan")
        for item in co2_data
    ]

    fig = plt.figure(figsize=(8, 5))
    try:
        plt.bar(years, emissions)
        plt.title(title, fontname="DejaVu Sans")
        plt.xlabel("Year")
        plt.ylabel("CO₂ Emissions (MtCO2e)")
        plt.tight_layout()

        buffer = BytesIO()
        plt.savefig(buffer, format="png")
        buffer.seek(0)
        graph_data = base64.b64encode(buffer.read()).decode("utf-8")
        buffer.close()
    finally:
        # メモリリーク防止のため、例外時も必ずクローズする
        plt.close(fig)

    return graph_data


def _parse_years(request):
    """開始年・終了年を検証する。``(start_year, end_year, error)`` を返す。"""
    try:
        start_year = int(request.POST.get("start_year", "").strip())
        end_year = int(request.POST.get("end_year", "").strip())
    except ValueError:
        return None, None, "無効な年が選択されました。"

    if not (MIN_YEAR <= start_year <= MAX_YEAR and MIN_YEAR <= end_year <= MAX_YEAR):
        return None, None, f"年は{MIN_YEAR}年から{MAX_YEAR}年の範囲で指定してください。"

    if end_year < start_year:
        return None, None, "終了年は開始年以降の年を選択してください。"

    return start_year, end_year, None


def _render_input_form(request):
    """国名のプルダウンを組み立てて入力フォームを表示する。"""
    return render(
        request,
        "weatherco2app/user_input_form.html",
        {"country_groups": COUNTRY_GROUPS},
    )


def user_input_view(request):
    """ユーザー入力フォームを表示する。"""
    return _render_input_form(request)


def submit_data(request):
    if request.method == "POST":
        country = request.POST.get("country", "").strip()

        start_year, end_year, error = _parse_years(request)
        if error:
            return render(request, "weatherco2app/error.html", {"error": error})

        country_code = to_iso3(country)
        if country_code is None:
            return render(
                request,
                "weatherco2app/error.html",
                {"error": f"{country}は有効な国名ではありません。正しい国名を入力してください。"},
            )

        english_country_name = to_english_name(country_code)

        try:
            co2_data = fetch_co2_data(country_code, start_year, end_year)
        except requests.exceptions.Timeout:
            logger.warning("World Bank API timed out for %s", country_code)
            return render(
                request,
                "weatherco2app/error.html",
                {"error": "APIリクエストがタイムアウトしました。しばらく待ってから再度お試しください。"},
            )
        except requests.exceptions.RequestException:
            logger.exception("World Bank API request failed for %s", country_code)
            return render(
                request,
                "weatherco2app/error.html",
                {"error": "データ取得に失敗しました。しばらく待ってから再度お試しください。"},
            )
        except ValueError:
            # JSON として解釈できないレスポンスが返ってきた場合
            logger.exception("World Bank API returned an invalid payload for %s", country_code)
            return render(
                request,
                "weatherco2app/error.html",
                {"error": "APIから想定外の応答が返されました。しばらく待ってから再度お試しください。"},
            )

        graph_data = build_graph(
            co2_data,
            f"CO₂ Emissions in {english_country_name} from {start_year} to {end_year}",
        )

        context = {
            "country": country,
            "start_year": start_year,
            "end_year": end_year,
            "co2_data": co2_data,
            "graph_data": graph_data,  # Base64 エンコードされた画像データ
        }

        # ダウンロードと再表示に使うため、結果をセッションに保存する
        request.session["co2_data"] = co2_data
        request.session["country"] = country
        request.session["start_year"] = start_year
        request.session["end_year"] = end_year
        request.session["graph_data"] = graph_data

        return render(request, "weatherco2app/result.html", context)

    # GET: ダウンロード要求、または直前の検索結果の再表示
    co2_data = request.session.get("co2_data")
    country = request.session.get("country")

    if "download" in request.GET:
        if not co2_data or not country:
            messages.error(request, "データが見つかりません。再度検索してください。")
            return redirect("weatherco2app:user_input")

        if request.GET["download"] == "csv":
            return download_csv(co2_data, country)
        if request.GET["download"] == "excel":
            return download_excel(co2_data, country)

    if not co2_data:
        return _render_input_form(request)

    context = {
        "country": country,
        "start_year": request.session.get("start_year"),
        "end_year": request.session.get("end_year"),
        "co2_data": co2_data,
        "graph_data": request.session.get("graph_data"),
    }
    return render(request, "weatherco2app/result.html", context)


def _attachment_headers(response, filename):
    """日本語ファイル名でも壊れないよう、RFC 6266 形式でヘッダーを設定する。"""
    quoted = urllib.parse.quote(filename)
    response["Content-Disposition"] = (
        f"attachment; filename=\"{quoted}\"; filename*=UTF-8''{quoted}"
    )
    return response


def download_csv(co2_data, country):
    """CO₂ データを CSV としてダウンロードさせる。"""
    response = HttpResponse(content_type="text/csv")
    _attachment_headers(response, f"{country}_co2_data.csv")

    writer = csv.writer(response)
    writer.writerow(["Year", "CO2 Emission (MtCO2e)"])
    for item in co2_data:
        writer.writerow([item["year"], item["co2_emission"]])

    return response


def download_excel(co2_data, country):
    """CO₂ データを Excel ファイルとしてダウンロードさせる。"""
    df = pd.DataFrame(co2_data).rename(
        columns={"year": "Year", "co2_emission": "CO2 Emission (MtCO2e)"}
    )

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    _attachment_headers(response, f"{country}_co2_data.xlsx")

    with pd.ExcelWriter(response, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="CO2 Emissions")

    return response
