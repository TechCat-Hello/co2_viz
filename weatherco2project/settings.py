import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv('DJANGO_SECRET_KEY')    # 環境変数から取得
if not SECRET_KEY:
    raise ValueError("DJANGO_SECRET_KEY is not set in the environment.")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.getenv('DEBUG', 'False').lower() == 'true'

ALLOWED_HOSTS = os.getenv('DJANGO_ALLOWED_HOSTS', '').split(',')
if not ALLOWED_HOSTS or ALLOWED_HOSTS == ['']:
    if DEBUG:
        ALLOWED_HOSTS = ['127.0.0.1', 'localhost', '[::1]']
    else:
        raise ValueError("ALLOWED_HOSTS must be set for production environments")

# HTTPS 前提のセキュリティ設定。
# ローカル開発は http で動かすため、DEBUG=True のときは無効にする
# （有効にするとローカルで https へリダイレクトされ、Cookie も送信されない）。
SESSION_COOKIE_SECURE = not DEBUG  # セッションIDをHTTPS経由でのみ送信
CSRF_COOKIE_SECURE = not DEBUG  # CSRFトークンをHTTPS経由でのみ送信
SECURE_SSL_REDIRECT = not DEBUG  # HTTPでアクセスするとHTTPSにリダイレクト

# HSTS（本番のみ）
SECURE_HSTS_SECONDS = 0 if DEBUG else 31536000  # 1年間のHSTS有効期限
SECURE_HSTS_INCLUDE_SUBDOMAINS = not DEBUG  # サブドメインにもHSTSを適用
SECURE_HSTS_PRELOAD = not DEBUG  # HSTSプリロードリストに追加

# Heroku はロードバランサーで TLS を終端するため、
# 元のリクエストが HTTPS だったかはこのヘッダーで判断する。
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Cookie を同一サイトに限定し、JavaScript から読めないようにする
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
CSRF_COOKIE_SAMESITE = 'Lax'

# リファラー経由で URL が外部に漏れないようにする
SECURE_REFERRER_POLICY = 'same-origin'

#ベースディレクトリにstaticfilesフォルダを作成、静的ファイルを保存
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATIC_URL = '/static/'

# Application definition

# 管理画面は使わないため django.contrib.admin は入れていない
# （ログインを持たない公開アプリなので、/admin/ を公開しないことで攻撃面を減らす）。
INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'weatherco2app',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    # WhiteNoise は SecurityMiddleware の直後に置くことが推奨されている
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'weatherco2project.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],  # テンプレートはアプリ配下（weatherco2app/templates/）に置く
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'weatherco2project.wsgi.application'


# もしHeroku環境であればPostgreSQLを使用し、ローカル開発環境であればSQLiteを使用
if os.getenv('DJANGO_ENV') == 'production':
    DATABASE_URL = os.getenv('DATABASE_URL')
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL is not set in the environment.")
    
    DATABASES = {
        'default': dj_database_url.config(default=DATABASE_URL)
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

# World Bank API のレスポンスを保存するキャッシュ。
# 国ごとに全期間（1960〜2024）をまとめて保存するので、一度取得した国は
# どの期間を指定されても API を呼び出さずに応答できる（キー数は国数と同じ）。
# CO₂ 排出量は年次で更新される統計なので、30 日保持して問題ない。
#
# プロセス内キャッシュ（LocMemCache）ではなく DB キャッシュを使う理由:
#   - Heroku の dyno は 1 日 1 回再起動するため、プロセス内だと毎日消える
#   - gunicorn が複数ワーカーで動くと、ワーカーごとに別のキャッシュになる
#   - Postgres はセッション用に既に使っており、追加のアドオンが要らない
# テーブルは Procfile の release フェーズで `createcachetable` が作成する。
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
        'LOCATION': 'co2_data_cache',
        'TIMEOUT': 60 * 60 * 24 * 30,  # 30 日
        'OPTIONS': {
            'MAX_ENTRIES': 1000,
        },
    }
}


# ログインを持たないアプリなので、ユーザー認証関連の設定は置いていない。

LANGUAGE_CODE = 'ja'

TIME_ZONE = 'Asia/Tokyo'

USE_I18N = True

USE_TZ = True

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Heroku ではログは標準出力に書き出すと heroku logs で確認できる
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {
            'format': '{levelname} {name} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'simple',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'INFO',
    },
    'loggers': {
        'django.request': {
            'handlers': ['console'],
            'level': 'ERROR',
            'propagate': False,
        },
    },
}


