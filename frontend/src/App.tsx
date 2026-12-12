import { BASENAME } from './lib/gate'
import { Suspense, lazy, type ComponentType } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider } from './lib/auth'
import { LoadError } from './lib/LoadError'
import { FeedbackProvider } from './ui/feedback'
import { MaintenanceGate } from './ui/Maintenance'
import { Loader } from './ui/Loader'

// Each screen is downloaded only when it is first opened, so visitors never fetch the management system.
function page<K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) {
  return lazy(async () => ({ default: (await load())[name] }))
}

const NotFound = page(() => import('./pages/NotFound'), 'NotFound')

// Sign-in
const ChangePasswordPage = page(() => import('./pages/auth/AuthPages'), 'ChangePasswordPage')
const ForgotPasswordPage = page(() => import('./pages/auth/AuthPages'), 'ForgotPasswordPage')
const LoginPage = page(() => import('./pages/auth/AuthPages'), 'LoginPage')
const RegisterPage = page(() => import('./pages/auth/AuthPages'), 'RegisterPage')
const VerifyEmailPage = page(() => import('./pages/auth/AuthPages'), 'VerifyEmailPage')

// Central website
const AboutPage = page(() => import('./pages/central/CentralSite'), 'AboutPage')
const CentralLayout = page(() => import('./pages/central/CentralSite'), 'CentralLayout')
const ContactPage = page(() => import('./pages/central/CentralSite'), 'ContactPage')
const FeedbackPage = page(() => import('./pages/central/CentralSite'), 'FeedbackPage')
const FaqPage = page(() => import('./pages/central/CentralSite'), 'FaqPage')
const FeaturesPage = page(() => import('./pages/central/CentralSite'), 'FeaturesPage')
const HomePage = page(() => import('./pages/central/CentralSite'), 'HomePage')
const HowItWorksPage = page(() => import('./pages/central/CentralSite'), 'HowItWorksPage')
const LegalPage = page(() => import('./pages/central/CentralSite'), 'LegalPage')
const PricingPage = page(() => import('./pages/central/CentralSite'), 'PricingPage')

// Company websites
const TenantAbout = page(() => import('./pages/tenant/TenantSite'), 'TenantAbout')
const TenantContact = page(() => import('./pages/tenant/TenantSite'), 'TenantContact')
const TenantFeedback = page(() => import('./pages/tenant/TenantSite'), 'TenantFeedback')
const TenantFaq = page(() => import('./pages/tenant/TenantSite'), 'TenantFaq')
const TenantHome = page(() => import('./pages/tenant/TenantSite'), 'TenantHome')
const TenantLayout = page(() => import('./pages/tenant/TenantSite'), 'TenantLayout')
const TenantPolicy = page(() => import('./pages/tenant/TenantSite'), 'TenantPolicy')
const TenantVehicleDetail = page(() => import('./pages/tenant/TenantVehicles'), 'TenantVehicleDetail')
const TenantVehicles = page(() => import('./pages/tenant/TenantVehicles'), 'TenantVehicles')
const CataloguePage = page(() => import('./pages/tenant/Enquiries'), 'CataloguePage')
const TenantEvents = page(() => import('./pages/tenant/Enquiries'), 'TenantEvents')
const TenantServices = page(() => import('./pages/tenant/Enquiries'), 'TenantServices')
const ReceiptView = page(() => import('./pages/tenant/ReceiptView'), 'ReceiptView')

// Customer account
const AccountLayout = page(() => import('./pages/account/AccountLayout'), 'AccountLayout')
const AccountOverview = page(() => import('./pages/account/bookings'), 'AccountOverview')
const AccountBookings = page(() => import('./pages/account/bookings'), 'AccountBookings')
const AccountBookingDetail = page(() => import('./pages/account/bookings'), 'AccountBookingDetail')
const AccountPayments = page(() => import('./pages/account/records'), 'AccountPayments')
const AccountDocuments = page(() => import('./pages/account/records'), 'AccountDocuments')
const AccountSaved = page(() => import('./pages/account/records'), 'AccountSaved')
const AccountNotifications = page(() => import('./pages/account/other'), 'AccountNotifications')
const AccountSettings = page(() => import('./pages/account/other'), 'AccountSettings')
const AccountSupport = page(() => import('./pages/account/other'), 'AccountSupport')

// Company staff
const CompanyLayout = page(() => import('./pages/company/CompanyLayout'), 'CompanyLayout')
const CompanyHome = page(() => import('./pages/company/CompanyLayout'), 'CompanyHome')
const BranchesPage = page(() => import('./pages/company/CompanyPages'), 'BranchesPage')
const StaffPage = page(() => import('./pages/company/CompanyPages'), 'StaffPage')
const DashboardPage = page(() => import('./pages/company/DashboardPage'), 'DashboardPage')
const TodayPage = page(() => import('./pages/company/TodayPage'), 'TodayPage')
const BookingsPage = page(() => import('./pages/company/BookingsPage'), 'BookingsPage')
const VehiclesPage = page(() => import('./pages/company/VehiclesPage'), 'VehiclesPage')
const CustomersPage = page(() => import('./pages/company/CustomersPage'), 'CustomersPage')
const PaymentsPage = page(() => import('./pages/company/PaymentsPage'), 'PaymentsPage')
const WithdrawalsPage = page(() => import('./pages/company/WithdrawalsPage'), 'WithdrawalsPage')
const TeamPage = page(() => import('./pages/platform/TeamPage'), 'TeamPage')
const GlobalDataPage = page(() => import('./pages/platform/GlobalDataPage'), 'GlobalDataPage')
const AnalyticsPage = page(() => import('./pages/platform/AnalyticsPage'), 'AnalyticsPage')
const PlatformWithdrawalsPage = page(() => import('./pages/company/WithdrawalsPage'), 'PlatformWithdrawalsPage')
const RefundsPage = page(() => import('./pages/company/RefundsPage'), 'RefundsPage')
const RentalsPage = page(() => import('./pages/company/RentalsPage'), 'RentalsPage')
const DepositsPage = page(() => import('./pages/company/DepositsPage'), 'DepositsPage')
const MaintenancePage = page(() => import('./pages/company/MaintenancePage'), 'MaintenancePage')
const ReportsPage = page(() => import('./pages/company/ReportsPage'), 'ReportsPage')
const RequestsPage = page(() => import('./pages/company/EnquiriesPages'), 'RequestsPage')
const ServicesPage = page(() => import('./pages/company/EnquiriesPages'), 'ServicesPage')
const PayrollPage = page(() => import('./pages/company/PayrollPage'), 'PayrollPage')
const MySalaryPage = page(() => import('./pages/company/PayrollPage'), 'MySalaryPage')
const CompanyPricingPage = page(() => import('./pages/company/PricingPage'), 'PricingPage')
const CompanySettingsPage = page(() => import('./pages/company/CompanySettingsPage'), 'CompanySettingsPage')
const CompanySiteSettings = page(() => import('./pages/company/CompanySiteSettings'), 'CompanySiteSettings')
const ConsoleNotifications = page(() => import('./pages/shared/StaffPages'), 'ConsoleNotifications')
const ConsoleAccount = page(() => import('./pages/shared/StaffPages'), 'ConsoleAccount')
const ContactMessagesPage = page(() => import('./pages/shared/ContactMessages'), 'ContactMessagesPage')
const FeedbackInboxPage = page(() => import('./pages/shared/FeedbackInbox'), 'FeedbackInboxPage')
const AuditLogPage = page(() => import('./pages/shared/AuditLogPage'), 'AuditLogPage')
const CompanySupportPage = page(() => import('./pages/company/FeedbackPages'), 'CompanySupportPage')
const CompanyReviewsPage = page(() => import('./pages/company/FeedbackPages'), 'CompanyReviewsPage')
const BillingPage = page(() => import('./pages/company/BillingPage'), 'BillingPage')
const MonitoringPage = page(() => import('./pages/platform/MonitoringPage'), 'MonitoringPage')
const InvoicesPage = page(() => import('./pages/platform/InvoicesPage'), 'InvoicesPage')

// Platform
const PlatformLayout = page(() => import('./pages/platform/PlatformPages'), 'PlatformLayout')
const PlatformDashboard = page(() => import('./pages/platform/PlatformPages'), 'PlatformDashboard')
const CompaniesPage = page(() => import('./pages/platform/PlatformPages'), 'CompaniesPage')
const PlansPage = page(() => import('./pages/platform/PlatformPages'), 'PlansPage')
const PlatformSettingsPage = page(() => import('./pages/platform/PlatformPages'), 'PlatformSettingsPage')
const BackupsPage = page(() => import('./pages/platform/BackupsPage'), 'BackupsPage')

const queryClient = new QueryClient()

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <FeedbackProvider>
          <BrowserRouter basename={BASENAME}>
            <LoadError>
            <MaintenanceGate>
              <Suspense fallback={<Loader variant="full" />}>
                <Routes>
                  {/* Central platform website (the homepage). There is deliberately no login link in its navbar. */}
                  <Route element={<CentralLayout />}>
                    <Route index element={<HomePage />} />
                    <Route path="features" element={<FeaturesPage />} />
                    <Route path="how-it-works" element={<HowItWorksPage />} />
                    <Route path="pricing" element={<PricingPage />} />
                    <Route path="faq" element={<FaqPage />} />
                    <Route path="about" element={<AboutPage />} />
                    <Route path="contact" element={<ContactPage />} />
                    <Route path="feedback" element={<FeedbackPage />} />
                    <Route path="legal/:doc" element={<LegalPage />} />
                  </Route>

                  {/* Platform login stays reachable by direct URL. */}
                  <Route path="/login" element={<LoginPage />} />
                  <Route path="/forgot-password" element={<ForgotPasswordPage />} />
                  <Route path="/change-password" element={<ChangePasswordPage />} />
                  <Route path="/receipts/:id" element={<ReceiptView />} />
                  <Route path="/c/:token" element={<CataloguePage />} />

                  <Route path="/platform" element={<PlatformLayout />}>
                    <Route index element={<PlatformDashboard />} />
                    <Route path="companies" element={<CompaniesPage />} />
                    <Route path="plans" element={<PlansPage />} />
                    <Route path="messages" element={<ContactMessagesPage />} />
                    <Route path="feedback" element={<FeedbackInboxPage />} />
                    <Route path="settings" element={<PlatformSettingsPage />} />
                    <Route path="backups" element={<BackupsPage />} />
                    <Route path="billing" element={<InvoicesPage />} />
                    <Route path="team" element={<TeamPage />} />
                    <Route path="data" element={<GlobalDataPage />} />
                    <Route path="analytics" element={<AnalyticsPage />} />
                    <Route path="health" element={<MonitoringPage />} />
                    <Route path="withdrawals" element={<PlatformWithdrawalsPage />} />
                    <Route path="audit" element={<AuditLogPage />} />
                    <Route path="account" element={<ConsoleAccount />} />
                  </Route>

                  <Route path="/company" element={<CompanyLayout />}>
                    <Route index element={<CompanyHome />} />
                    <Route path="dashboard" element={<DashboardPage />} />
                    <Route path="today" element={<TodayPage />} />
                    <Route path="bookings" element={<BookingsPage />} />
                    <Route path="rentals" element={<RentalsPage />} />
                    <Route path="deposits" element={<DepositsPage />} />
                    <Route path="requests" element={<RequestsPage />} />
                    <Route path="customers" element={<CustomersPage />} />
                    <Route path="vehicles" element={<VehiclesPage />} />
                    <Route path="maintenance" element={<MaintenancePage />} />
                    <Route path="payments" element={<PaymentsPage />} />
                    <Route path="refunds" element={<RefundsPage />} />
                    <Route path="withdrawals" element={<WithdrawalsPage />} />
                    <Route path="pricing" element={<CompanyPricingPage />} />
                    <Route path="payroll" element={<PayrollPage />} />
                    <Route path="my-salary" element={<MySalaryPage />} />
                    <Route path="reports" element={<ReportsPage />} />
                    <Route path="branches" element={<BranchesPage />} />
                    <Route path="staff" element={<StaffPage />} />
                    <Route path="services" element={<ServicesPage />} />
                    <Route path="settings" element={<CompanySettingsPage />} />
                    <Route path="billing" element={<BillingPage />} />
                    <Route path="support" element={<CompanySupportPage />} />
                    <Route path="reviews" element={<CompanyReviewsPage />} />
                    <Route path="audit" element={<AuditLogPage />} />
                    <Route path="site" element={<CompanySiteSettings />} />
                    <Route path="messages" element={<ContactMessagesPage />} />
                    <Route path="feedback" element={<FeedbackInboxPage />} />
                    <Route path="notifications" element={<ConsoleNotifications />} />
                    <Route path="account" element={<ConsoleAccount />} />
                  </Route>

                  {/* The customer's system: its own sidebar, outside the company website layout. */}
                  <Route path="/rentals/:slug/account" element={<AccountLayout />}>
                    <Route index element={<AccountOverview />} />
                    <Route path="bookings" element={<AccountBookings />} />
                    <Route path="bookings/:id" element={<AccountBookingDetail />} />
                    <Route path="payments" element={<AccountPayments />} />
                    <Route path="documents" element={<AccountDocuments />} />
                    <Route path="saved" element={<AccountSaved />} />
                    <Route path="notifications" element={<AccountNotifications />} />
                    <Route path="settings" element={<AccountSettings />} />
                    <Route path="support" element={<AccountSupport />} />
                  </Route>

                  {/* Individual company websites */}
                  <Route path="/rentals/:slug" element={<TenantLayout />}>
                    <Route index element={<TenantHome />} />
                    <Route path="vehicles" element={<TenantVehicles />} />
                    <Route path="vehicles/:id" element={<TenantVehicleDetail />} />
                    <Route path="about" element={<TenantAbout />} />
                    <Route path="faq" element={<TenantFaq />} />
                    <Route path="services" element={<TenantServices />} />
                    <Route path="events" element={<TenantEvents />} />
                    <Route path="contact" element={<TenantContact />} />
                    <Route path="feedback" element={<TenantFeedback />} />
                    <Route path="policies/:key" element={<TenantPolicy />} />
                  </Route>
                  <Route path="/rentals/:slug/login" element={<LoginPage />} />
                  <Route path="/rentals/:slug/forgot-password" element={<ForgotPasswordPage />} />
                  <Route path="/rentals/:slug/register" element={<RegisterPage />} />
                  <Route path="/rentals/:slug/verify-email" element={<VerifyEmailPage />} />
                  <Route path="*" element={<NotFound />} />
                </Routes>
              </Suspense>
            </MaintenanceGate>
            </LoadError>
          </BrowserRouter>
        </FeedbackProvider>
      </AuthProvider>
    </QueryClientProvider>
  )
}
