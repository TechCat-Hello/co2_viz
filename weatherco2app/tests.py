"""weatherco2app のテスト。

HTTPS 強制（SECURE_SSL_REDIRECT）は本番向けの設定なので、
ビュー経由のテストでは無効にしてアプリ自身の挙動だけを検証する。
キャッシュはテスト間で共有されないよう、プロセス内キャッシュに差し替えて毎回空にする。
"""

import base64
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pycountry
import requests
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from weatherco2app import views
from weatherco2app.countries import COUNTRY_GROUPS, to_english_name, to_iso3
from weatherco2app.management.commands.warm_cache import Command as WarmCacheCommand

TEST_CACHES = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
}


@override_settings(CACHES=TEST_CACHES)
class CacheIsolatedTestCase(TestCase):
    """キャッシュが前のテストの結果を持ち越さないようにする基底クラス。"""

    def setUp(self):
        super().setUp()
        cache.clear()


def fake_world_bank_payload(rows):
    """World Bank API の 2 要素構造（メタ情報 + データ）を模したレスポンス本体。"""
    return [{"page": 1, "total": len(rows)}, rows]


def fake_response(status_code=200, payload=None):
    response = MagicMock()
    response.status_code = status_code
    response.json.return_value = payload
    response.raise_for_status.return_value = None
    return response


@contextmanager
def patched_session(payload=None, exception=None, responses=None):
    """``views._build_session`` を差し替える。再試行の待機は実時間を使わない。"""
    session = MagicMock()
    if exception is not None:
        session.get.side_effect = exception
    elif responses is not None:
        session.get.side_effect = responses
    else:
        session.get.return_value = fake_response(payload=payload)

    with (
        patch.object(views, "_build_session", return_value=session),
        patch.object(views.time, "sleep"),
    ):
        yield session


class FakeClock:
    """自分で進める時計。実時間を待たずに最悪ケースを再現するために使う。"""

    def __init__(self):
        self.elapsed = 0.0

    def __call__(self):
        return self.elapsed

    def advance(self, seconds):
        self.elapsed += seconds


class CountryLookupTests(TestCase):
    def test_known_country_name_is_converted_to_iso3(self):
        self.assertEqual(to_iso3("日本"), "JPN")

    def test_alias_country_names_map_to_the_same_code(self):
        self.assertEqual(to_iso3("アメリカ"), to_iso3("アメリカ合衆国"))

    def test_unknown_country_name_returns_none(self):
        self.assertIsNone(to_iso3("ワカンダ"))

    def test_iso3_is_converted_to_english_name(self):
        self.assertEqual(to_english_name("JPN"), "Japan")

    def test_unknown_iso3_falls_back_to_the_code(self):
        self.assertEqual(to_english_name("XXX"), "XXX")


class FetchCo2DataTests(CacheIsolatedTestCase):
    def test_years_missing_from_the_api_are_filled_with_no_data(self):
        rows = [
            {"date": "2000", "value": 1000.0},
            {"date": "2002", "value": 1200.0},
        ]
        with patched_session(fake_world_bank_payload(rows)):
            result = views.fetch_co2_data("JPN", 2000, 2002)

        self.assertEqual(
            result,
            [
                {"year": 2000, "co2_emission": 1000.0},
                {"year": 2001, "co2_emission": views.NO_DATA},
                {"year": 2002, "co2_emission": 1200.0},
            ],
        )

    def test_null_values_from_the_api_become_no_data(self):
        rows = [{"date": "1999", "value": None}]
        with patched_session(fake_world_bank_payload(rows)):
            result = views.fetch_co2_data("JPN", 1999, 1999)

        self.assertEqual(result, [{"year": 1999, "co2_emission": views.NO_DATA}])

    def test_empty_result_set_still_covers_the_whole_period(self):
        with patched_session(fake_world_bank_payload([])):
            result = views.fetch_co2_data("JPN", 1990, 1993)

        self.assertEqual([item["year"] for item in result], [1990, 1991, 1992, 1993])
        self.assertTrue(all(item["co2_emission"] == views.NO_DATA for item in result))

    def test_results_are_sorted_by_year_even_if_the_api_is_not(self):
        rows = [
            {"date": "2002", "value": 3.0},
            {"date": "2000", "value": 1.0},
            {"date": "2001", "value": 2.0},
        ]
        with patched_session(fake_world_bank_payload(rows)):
            result = views.fetch_co2_data("JPN", 2000, 2002)

        self.assertEqual([item["year"] for item in result], [2000, 2001, 2002])


class ApiTimeBudgetTests(CacheIsolatedTestCase):
    """Heroku のルーターは 30 秒で H12 を返し、Django のエラー画面も表示できない。

    上流がハングしたときに「Application error」ではなく自前のエラー画面を
    出せるよう、API 呼び出しは必ずその制限より手前で諦める必要がある。
    """

    def test_a_hanging_api_is_abandoned_before_the_heroku_router_limit(self):
        clock = FakeClock()
        session = MagicMock()

        def hang(url, params=None, timeout=None):
            # 各試行が読み取りタイムアウトいっぱいまで待たされる最悪ケース
            clock.advance(timeout[1])
            raise requests.exceptions.ReadTimeout("read timed out")

        session.get.side_effect = hang

        with (
            patch.object(views, "_build_session", return_value=session),
            patch.object(views.time, "monotonic", clock),
            patch.object(views.time, "sleep", clock.advance),
        ):
            with self.assertRaises(requests.exceptions.Timeout):
                views.fetch_co2_data("ESP", 2000, 2019)

        self.assertGreaterEqual(session.get.call_count, 1)
        self.assertLessEqual(clock.elapsed, views.API_TIME_BUDGET)
        self.assertLess(clock.elapsed, views.HEROKU_ROUTER_LIMIT)

    def test_a_temporary_server_error_is_retried(self):
        rows = [{"date": "2000", "value": 1.0}]
        responses = [
            fake_response(status_code=503),
            fake_response(status_code=200, payload=fake_world_bank_payload(rows)),
        ]
        with patched_session(responses=responses) as session:
            result = views.fetch_co2_data("ESP", 2000, 2000)

        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(result, [{"year": 2000, "co2_emission": 1.0}])


class CacheTests(CacheIsolatedTestCase):
    """World Bank API は不安定なので、同じ問い合わせを繰り返さない。"""

    def test_a_repeated_search_is_served_from_the_cache(self):
        rows = [{"date": "2000", "value": 310.3327}]
        payload = fake_world_bank_payload(rows)

        with patched_session(payload) as session:
            first = views.fetch_co2_data("ESP", 2000, 2000)
        with patched_session(payload) as session_again:
            second = views.fetch_co2_data("ESP", 2000, 2000)

        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(session_again.get.call_count, 0, "2回目は API を呼び出してはいけない")
        self.assertEqual(first, second)

    def test_a_failed_request_is_not_cached(self):
        # 一時的な障害を 24 時間キャッシュしてしまうと、API が復旧しても画面が直らない
        with patched_session(exception=requests.exceptions.Timeout()):
            with self.assertRaises(requests.exceptions.Timeout):
                views.fetch_co2_data("ESP", 2000, 2000)

        rows = [{"date": "2000", "value": 310.3327}]
        with patched_session(fake_world_bank_payload(rows)) as session:
            result = views.fetch_co2_data("ESP", 2000, 2000)

        self.assertEqual(session.get.call_count, 1, "復旧後は API を呼び直す必要がある")
        self.assertEqual(result, [{"year": 2000, "co2_emission": 310.3327}])

    def test_different_countries_do_not_share_an_entry(self):
        with patched_session(fake_world_bank_payload([{"date": "2000", "value": 1.0}])):
            spain = views.fetch_co2_data("ESP", 2000, 2000)
        with patched_session(fake_world_bank_payload([{"date": "2000", "value": 2.0}])):
            france = views.fetch_co2_data("FRA", 2000, 2000)

        self.assertEqual(spain, [{"year": 2000, "co2_emission": 1.0}])
        self.assertEqual(france, [{"year": 2000, "co2_emission": 2.0}])

    def test_another_period_of_a_cached_country_does_not_call_the_api(self):
        # キャッシュを国単位にしている理由そのもの。
        # 期間を変えても API を呼び出さないので、事前に全 100 か国を埋めれば
        # どんな期間を入力されても即座に表示できる。
        rows = [
            {"date": "2000", "value": 1.0},
            {"date": "2001", "value": 2.0},
            {"date": "2002", "value": 3.0},
        ]
        with patched_session(fake_world_bank_payload(rows)):
            views.fetch_co2_data("ESP", 2000, 2000)

        with patched_session(fake_world_bank_payload([])) as session:
            other_period = views.fetch_co2_data("ESP", 2001, 2002)

        self.assertEqual(session.get.call_count, 0, "別の期間でも API を呼び出してはいけない")
        self.assertEqual(
            other_period,
            [
                {"year": 2001, "co2_emission": 2.0},
                {"year": 2002, "co2_emission": 3.0},
            ],
        )

    def test_the_whole_year_range_is_requested_so_the_cache_can_be_reused(self):
        with patched_session(fake_world_bank_payload([])) as session:
            views.fetch_co2_data("ESP", 2005, 2006)

        params = session.get.call_args.kwargs["params"]
        self.assertEqual(params["date"], f"{views.MIN_YEAR}:{views.MAX_YEAR}")

    def test_force_refetches_an_already_cached_country(self):
        with patched_session(fake_world_bank_payload([{"date": "2000", "value": 1.0}])):
            views.load_country_data("ESP")

        with patched_session(fake_world_bank_payload([{"date": "2000", "value": 9.0}])) as session:
            refreshed = views.load_country_data("ESP", force=True)

        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(refreshed, {2000: 9.0})


class CountryTableTests(TestCase):
    """国の一覧は手で保守するデータなので、壊れていないことを機械的に確かめる。"""

    def test_every_entry_has_a_real_iso3_code_and_is_listed_once(self):
        # コードを打ち間違えても例外は出ず、その国だけ常に「No data」になる。
        # 表示名が重複していると、後ろの定義が前を上書きして気づけない。
        entries = [(name, iso3) for _region, members in COUNTRY_GROUPS for name, iso3 in members]
        names = [name for name, _iso3 in entries]
        codes = [iso3 for _name, iso3 in entries]

        unknown = [iso3 for iso3 in codes if pycountry.countries.get(alpha_3=iso3) is None]
        self.assertEqual(unknown, [], "ISO3 コードが存在しません")
        self.assertEqual(len(names), len(set(names)), "表示名が重複しています")
        self.assertEqual(len(codes), len(set(codes)), "同じ国が二重に登録されています")

    def test_every_selectable_country_passes_server_side_validation(self):
        for _region, members in COUNTRY_GROUPS:
            for name, iso3 in members:
                with self.subTest(country=name):
                    self.assertEqual(to_iso3(name), iso3)


@override_settings(SECURE_SSL_REDIRECT=False)
class InputFormTests(TestCase):
    def test_the_form_offers_the_countries_as_a_dropdown(self):
        # 文脈の受け渡しを忘れても画面は 200 で表示され、
        # 選択肢が空のまま誰も気づかない、という壊れ方をする。
        response = self.client.get(reverse("weatherco2app:user_input"))

        self.assertContains(response, '<select id="country" name="country"', html=False)
        self.assertContains(response, '<optgroup label="アジア">', html=False)
        self.assertContains(response, '<option value="日本">日本</option>', html=False)
        self.assertContains(response, '<option value="フィンランド">', html=False)


class WarmCacheCommandTests(TestCase):
    def test_the_help_text_prints_on_a_japanese_windows_console(self):
        # Windows の日本語コンソールは cp932。help に「CO₂」のような cp932 に無い
        # 文字を入れると `manage.py warm_cache --help` が UnicodeEncodeError で
        # 落ちる。Linux（CI / Heroku）では再現しないので、ここで止める。
        parser = WarmCacheCommand().create_parser("manage.py", "warm_cache")
        parser.format_help().encode("cp932")


class BuildGraphTests(TestCase):
    def test_graph_is_returned_as_a_base64_encoded_png(self):
        co2_data = [
            {"year": 2000, "co2_emission": 100.0},
            {"year": 2001, "co2_emission": views.NO_DATA},
        ]
        encoded = views.build_graph(co2_data, "title")

        self.assertIsNotNone(encoded)
        self.assertTrue(base64.b64decode(encoded).startswith(b"\x89PNG"))

    def test_no_graph_is_produced_without_data(self):
        self.assertIsNone(views.build_graph([], "title"))


@override_settings(SECURE_SSL_REDIRECT=False)
class SubmitDataTests(CacheIsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("weatherco2app:submit_data")

    def post(self, **overrides):
        payload = {"country": "日本", "start_year": "2000", "end_year": "2002"}
        payload.update(overrides)
        return self.client.post(self.url, payload)

    def test_valid_request_renders_the_table_and_the_graph(self):
        rows = [{"date": "2000", "value": 1234.5}]
        with patched_session(fake_world_bank_payload(rows)):
            response = self.post()

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "weatherco2app/result.html")
        self.assertContains(response, "1234.5")
        self.assertIsNotNone(response.context["graph_data"])

    def test_unknown_country_name_is_rejected(self):
        response = self.post(country="ワカンダ")

        self.assertTemplateUsed(response, "weatherco2app/error.html")
        self.assertContains(response, "有効な国名ではありません")

    def test_end_year_before_start_year_is_rejected(self):
        response = self.post(start_year="2010", end_year="2005")

        self.assertTemplateUsed(response, "weatherco2app/error.html")
        self.assertContains(response, "終了年は開始年以降")

    def test_non_numeric_year_is_rejected(self):
        response = self.post(start_year="去年")

        self.assertTemplateUsed(response, "weatherco2app/error.html")
        self.assertContains(response, "無効な年")

    def test_year_outside_the_supported_range_is_rejected(self):
        # フォームの min/max はブラウザ側の制限なので、サーバー側でも弾く必要がある
        response = self.post(start_year="1800", end_year="1900")

        self.assertTemplateUsed(response, "weatherco2app/error.html")
        self.assertContains(response, "範囲で指定してください")

    def test_api_timeout_is_shown_as_an_error_page(self):
        with patched_session(exception=requests.exceptions.Timeout()):
            # assertLogs は失敗をログに残していることの確認も兼ねる
            with self.assertLogs("weatherco2app.views", level="WARNING"):
                response = self.post()

        self.assertTemplateUsed(response, "weatherco2app/error.html")
        self.assertContains(response, "タイムアウト")

    def test_api_failure_does_not_leak_internal_details(self):
        failure = requests.exceptions.ConnectionError("https://secret.internal")
        with patched_session(exception=failure):
            with self.assertLogs("weatherco2app.views", level="ERROR"):
                response = self.post()

        self.assertTemplateUsed(response, "weatherco2app/error.html")
        self.assertNotContains(response, "secret.internal")

    def test_get_without_a_previous_search_shows_the_input_form(self):
        response = self.client.get(self.url)

        self.assertTemplateUsed(response, "weatherco2app/user_input_form.html")


@override_settings(SECURE_SSL_REDIRECT=False)
class DownloadTests(CacheIsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.url = reverse("weatherco2app:submit_data")
        rows = [{"date": "2000", "value": 1234.5}, {"date": "2001", "value": None}]
        with patched_session(fake_world_bank_payload(rows)):
            self.client.post(
                self.url,
                {"country": "日本", "start_year": "2000", "end_year": "2001"},
            )

    def test_csv_download_contains_the_searched_data(self):
        response = self.client.get(self.url, {"download": "csv"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        body = response.content.decode("utf-8")
        self.assertIn("Year,CO2 Emission (MtCO2e)", body)
        self.assertIn("2000,1234.5", body)
        self.assertIn(f"2001,{views.NO_DATA}", body)

    def test_csv_filename_is_percent_encoded_for_japanese_country_names(self):
        response = self.client.get(self.url, {"download": "csv"})

        # 日本語をそのまま入れるとヘッダーが壊れるため、URL エンコードされている必要がある
        self.assertIn("filename*=UTF-8''", response["Content-Disposition"])
        self.assertNotIn("日本", response["Content-Disposition"])

    def test_excel_download_returns_an_xlsx_file(self):
        response = self.client.get(self.url, {"download": "excel"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        # xlsx は ZIP 形式なので PK シグネチャで始まる
        self.assertTrue(response.content.startswith(b"PK"))

    def test_download_without_a_previous_search_redirects_to_the_form(self):
        self.client.session.flush()
        fresh_client = self.client_class()
        response = fresh_client.get(self.url, {"download": "csv"})

        self.assertRedirects(response, reverse("weatherco2app:user_input"))
