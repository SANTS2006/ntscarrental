from django.urls import path

from . import views

doc_list = views.MyDocumentViewSet.as_view({"get": "list", "post": "create"})
doc_detail = views.MyDocumentViewSet.as_view({"delete": "destroy"})
doc_url = views.MyDocumentViewSet.as_view({"get": "url"})
saved_list = views.SavedVehicleViewSet.as_view({"get": "list", "post": "create"})
saved_detail = views.SavedVehicleViewSet.as_view({"delete": "destroy"})
customers = views.CustomerViewSet.as_view({"get": "list", "post": "create"})
customer_detail = views.CustomerViewSet.as_view({"get": "retrieve"})

urlpatterns = [
    path("me/", views.MyProfileView.as_view(), name="customer-me"),
    path("me/documents/", doc_list, name="customer-documents"),
    path("me/documents/<uuid:pk>/", doc_detail, name="customer-document"),
    path("me/documents/<uuid:pk>/url/", doc_url, name="customer-document-url"),
    path("me/saved-vehicles/", saved_list, name="customer-saved"),
    path("me/saved-vehicles/<uuid:pk>/", saved_detail, name="customer-saved-detail"),
    path("", customers, name="customer-list"),
    path("<uuid:pk>/", customer_detail, name="customer-detail"),
    path("<uuid:customer_id>/documents/", views.StaffCustomerDocuments.as_view(), name="customer-staff-docs"),
    path("<uuid:customer_id>/documents/<uuid:doc_id>/url/", views.StaffDocumentUrl.as_view(),
         name="customer-staff-doc-url"),
    path("<uuid:customer_id>/documents/<uuid:doc_id>/review/", views.StaffDocumentReview.as_view(),
         name="customer-staff-doc-review"),
]
