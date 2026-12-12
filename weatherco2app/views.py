import base64
import csv
import logging
import urllib.parse
from io import BytesIO

import matplotlib

matplotlib.use("Agg")  # GUI のない環境で描画するため、先にバックエンドを設定する

import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
import requests  # noqa: E402
from django.contrib import messages  # noqa: E402
from django.http import HttpResponse  # noqa: E402
from django.shortcuts import redirect, render  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from requests.adapters import HTTPAdapter  # noqa: E402
from urllib3.util.retry import Retry  # noqa: E402

from .countries import to_english_name, to_iso3  # noqa: E402

logger = logging.getLogger(__name__)

# World Bank の CO₂ 排出量指標（単位: Mt CO₂e）
WORLD_BANK_INDICATOR = "EN.GHG.CO2.MT.CE.AR5"
WORLD_BANK_API = "https://api.worldbank.org/v2/country/{iso3}/indicator/{indicator}"

# World Bank が提供するデータの範囲。フォームの min/max と揃えている。
MIN_YEAR = 1960
MAX_YEAR = 2024

NO_DATA = "No data"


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
    """一時的な遅延や 5xx に耐えるため、再試行つきの HTTP セッションを作る。"""
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET"],
        raise_on_status=False,
    )
    session = requests.Session()
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def fetch_co2_data(iso3_code, start_year, end_year):
    """World Bank API から CO₂ 排出量を取得し、年の昇順で返す。

    データが無い年も ``NO_DATA`` で埋めて、指定期間が途切れないようにする。
    """
    api_url = WORLD_BANK_API.format(iso3=iso3_code, indicator=WORLD_BANK_INDICATOR)
    params = {
        "date": f"{start_year}:{end_year}",
        "format": "json",
        "per_page": 500,
    }

    session = _build_session()
    try:
        # 接続 10 秒、読み取り 30 秒
        response = session.get(api_url, params=params, timeout=(10, 30))
        response.raise_for_status()
        payload = response.json()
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


def user_input_view(request):
    """ユーザー入力フォームを表示する。"""
    return render(request, "weatherco2app/user_input_form.html")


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
        return render(request, "weatherco2app/user_input_form.html")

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
    df = pd.DataFrame(co2_data).rename(columns={"co2_emission": "CO2 Emission (MtCO2e)"})

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    _attachment_headers(response, f"{country}_co2_data.xlsx")

    with pd.ExcelWriter(response, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="CO2 Emissions")

    return response
