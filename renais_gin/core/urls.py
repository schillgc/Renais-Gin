from django.urls import path
from . import views
from . import alexa_oauth

app_name = 'core'

urlpatterns = [
    path('alexa/account/', alexa_oauth.alexa_account, name='alexa_account'),
    path('alexa/oauth/authorize/', alexa_oauth.alexa_authorize, name='alexa_oauth_authorize'),
    path('alexa/oauth/token/', alexa_oauth.alexa_token, name='alexa_oauth_token'),

    path('', views.dashboard, name='dashboard'),
    path('gin-guide/', views.gin_discovery, name='gin_discovery'),
    path('gin-guide/<slug:slug>/shelf/', views.gin_shelf_update, name='gin_shelf_update'),
    path('gin-guide/<slug:slug>/tastings/', views.gin_tasting_create, name='gin_tasting_create'),
    path('gin-guide/tastings/<int:tasting_id>/delete/', views.gin_tasting_delete, name='gin_tasting_delete'),
    path('register-bottle/', views.register_bottle, name='register_bottle'),
    path('submit-pledge/<str:bottle_id>/', views.submit_pledge, name='submit_pledge'),
    path('ai/pledge-coach/', views.ai_pledge_coach, name='ai_pledge_coach'),
    path('api/translate-interface/', views.api_translate_interface, name='api_translate_interface'),
    path('validate-pledge/<int:pledge_id>/', views.validate_pledge, name='validate_pledge'),
    path('api/holidays/', views.api_holidays, name='api_holidays'),
    path('api/goodwill/', views.api_goodwill, name='api_goodwill'),
    path('api/holiday-image/', views.api_holiday_image, name='api_holiday_image'),
    path(
        'api/holiday-images/<int:image_id>/',
        views.api_holiday_image_file,
        name='api_holiday_image_file',
    ),
    path('api/metrics/', views.api_movement_metrics, name='api_metrics'),
    path('upload-pdf/', views.upload_pdf, name='upload_pdf'),
    path('download-pdf/<int:pdf_id>/', views.download_pdf, name='download_pdf'),
    path('download-report/<int:report_id>/', views.download_report, name='download_report'),
    path('pdf/<str:pdf_name>/', views.view_static_pdf, name='view_static_pdf'),
    path('generate-report/', views.generate_impact_report, name='generate_report'),
    path('generate-report/<int:pledge_id>/', views.generate_impact_report, name='generate_pledge_report'),
    path('signup/', views.signup, name='signup'),
    path('circles/', views.circle_list, name='circle_list'),
    path('circles/create/', views.circle_create, name='circle_create'),
    path('circles/<int:circle_id>/', views.circle_detail, name='circle_detail'),
    path('circles/<int:circle_id>/join/', views.circle_join, name='circle_join'),
    path('circles/<int:circle_id>/leave/', views.circle_leave, name='circle_leave'),
]
