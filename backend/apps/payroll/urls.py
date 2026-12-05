from django.urls import path

from . import views

urlpatterns = [
    path("structures/", views.StructureView.as_view(), name="payroll-structures"),
    path("employees/", views.PayrollEmployeesView.as_view(), name="payroll-employees"),
    path("runs/", views.RunListView.as_view(), name="payroll-runs"),
    path("runs/<uuid:run_id>/", views.RunDetailView.as_view(), name="payroll-run"),
    path("runs/<uuid:run_id>/approve/", views.RunActionView.as_view(action="approve"), name="payroll-approve"),
    path("runs/<uuid:run_id>/cancel/", views.RunActionView.as_view(action="cancel"), name="payroll-cancel"),
    path("items/<uuid:item_id>/adjust/", views.AdjustView.as_view(), name="payroll-adjust"),
    path("items/<uuid:item_id>/pay/", views.PayView.as_view(), name="payroll-pay"),
    path("items/<uuid:item_id>/payslip/", views.PayslipView.as_view(), name="payroll-payslip"),
    path("me/", views.MySalaryView.as_view(), name="my-salary"),
]
