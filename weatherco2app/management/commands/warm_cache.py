"""全対象国の CO2 排出量データをキャッシュに読み込む管理コマンド。

このファイルの表示文字列に「CO₂」の下付き文字を使わないこと。
Windows の日本語コンソール（cp932）に出力できず、``--help`` が
UnicodeEncodeError で落ちる。

World Bank API は時折応答しなくなるため、デモの前に実行しておくと
API の状態に関係なくアプリが即座に結果を返せる。実行は任意で、
行わなくてもアプリは正常に動作する（検索のたびにキャッシュが埋まる）。

    python manage.py warm_cache
    heroku run python manage.py warm_cache --app co2-viz

API がダウンしていると 1 国あたり約 15 秒かかるため、失敗した国だけを
時間をおいて再試行する。
"""

import time

import requests
from django.core.management.base import BaseCommand

from weatherco2app.countries import COUNTRY_TO_ISO3
from weatherco2app.views import NO_DATA, load_country_data


class Command(BaseCommand):
    help = "全対象国の CO2 排出量データを取得してキャッシュに保存する"

    def add_arguments(self, parser):
        parser.add_argument(
            "--retries",
            type=int,
            default=3,
            help="失敗した国をやり直す回数（既定: 3）",
        )
        parser.add_argument(
            "--wait",
            type=float,
            default=30.0,
            help="やり直すまでの待機秒数（既定: 30）",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="キャッシュ済みの国も取得し直す",
        )

    def handle(self, *args, **options):
        pending = sorted(set(COUNTRY_TO_ISO3.values()))
        total = len(pending)
        no_data = []
        self.stdout.write(f"{total} か国のデータをキャッシュします")

        for attempt in range(1, options["retries"] + 1):
            if not pending:
                break
            if attempt > 1:
                self.stdout.write(
                    f"\n{len(pending)} か国が未取得です。"
                    f"{options['wait']:.0f} 秒待ってからやり直します（{attempt}/{options['retries']}）"
                )
                time.sleep(options["wait"])

            failed = []
            for iso3 in pending:
                try:
                    by_year = load_country_data(iso3, force=options["force"])
                except requests.exceptions.RequestException as exc:
                    failed.append(iso3)
                    self.stdout.write(f"  {iso3}: 失敗 ({type(exc).__name__})")
                else:
                    # 値が 1 件も無い国は、選べるのに必ず「No data」になる。
                    # 一覧に混ざっていても気づきにくいので、ここで目立たせる。
                    years = sum(1 for value in by_year.values() if value != NO_DATA)
                    if years:
                        self.stdout.write(f"  {iso3}: {years} 年分")
                    else:
                        no_data.append(iso3)
                        self.stdout.write(
                            self.style.WARNING(f"  {iso3}: データなし（一覧から外すか要検討）")
                        )
            pending = failed

        cached = total - len(pending)
        self.stdout.write("")
        if pending:
            self.stdout.write(
                self.style.WARNING(
                    f"{cached}/{total} か国をキャッシュしました。"
                    f"未取得: {', '.join(pending)}"
                )
            )
            self.stdout.write(
                "World Bank API が応答していない可能性があります。"
                "時間をおいて再実行してください。"
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(f"{cached}/{total} か国すべてをキャッシュしました")
            )

        if no_data:
            self.stdout.write(
                self.style.WARNING(
                    f"World Bank にデータが無い国: {', '.join(sorted(set(no_data)))}"
                )
            )
