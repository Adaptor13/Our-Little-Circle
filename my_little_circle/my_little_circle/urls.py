"""
URL configuration for my_little_circle project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from outings import views
from outings.language import switch_language
from django.contrib import admin
from django.urls import include, path
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path("admin/", admin.site.urls),
    # Before auth.urls so our login view (session return fallback) wins.
    path("accounts/login/", views.CircleLoginView.as_view(), name="login"),
    # "Forgot your password?": the same URL names as django.contrib.auth.urls,
    # with our styled forms and pages. password_reset_complete comes from
    # auth.urls and renders templates/registration/password_reset_complete.html.
    path("accounts/password_reset/", views.CirclePasswordResetView.as_view(), name="password_reset"),
    path("accounts/password_reset/done/", views.password_reset_done, name="password_reset_done"),
    path(
        "accounts/reset/<uidb64>/<token>/",
        views.CirclePasswordResetConfirmView.as_view(),
        name="password_reset_confirm",
    ),
    path("accounts/", include("django.contrib.auth.urls")),
    path("accounts/register/", views.register, name="register"),
    # POST-only, for the header switcher: Django's set_language + Profile.language.
    path("i18n/setlang/", switch_language, name="set_language"),
    path("", include("outings.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
