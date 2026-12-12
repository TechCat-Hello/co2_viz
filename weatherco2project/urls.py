"""weatherco2project のルート URL 設定。

管理画面は使わないため、公開しているのはアプリの画面だけ。
詳細は https://docs.djangoproject.com/en/5.2/topics/http/urls/
"""

from django.urls import include, path

urlpatterns = [
    path('', include('weatherco2app.urls')),  # weatherco2app の全ての URL を含む
]
