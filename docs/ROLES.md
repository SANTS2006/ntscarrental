# Users, roles and permissions

| Role | Scope |
|---|---|
| Platform administrator | The whole platform: companies, plans, platform settings. Backups need a separate grant. |
| Company administrator | One company; holds every company permission. |
| Branch manager, rental agent, cashier, fleet officer, mechanic | Their company, limited to their branch. |
| Accountant | Their company. |
| Customer | Only their own bookings, documents, receipts and deposits. Email must be verified. |

## Several roles on one account
A company administrator gives a staff member more roles with the **Roles** button on the staff page, each with its
own branch and extra permissions. The person switches under **Switch role** in the account menu.

- Only the role in use grants anything; the server checks it on every request. The other roles wait unused.
- The role in use belongs to the account, not the device: switching on a phone also switches an open computer.
- Notices that depend on permissions follow the role in use. Company emails to administrators, fleet reminders and
  scheduled reports still reach someone who has switched away from the role that earns them. Notifications already
  received stay in the list.
- An administrator may add roles to their own account but cannot remove their administrator role.
- Only a company administrator can manage an account that holds more than one role.
- Rules against approving your own refund, pay or cash drawer follow the person, not the role (a company
  administrator keeps the exceptions they already had).

## Default permissions of staff roles
| Permission | Branch Manager | Rental Agent | Cashier | Fleet Officer | Accountant | Mechanic |
|---|:-:|:-:|:-:|:-:|:-:|:-:|
| Register and manage staff (`staff.manage`) | yes |  |  |  |  |  |
| Manage branches (`branches.manage`) |  |  |  |  |  |  |
| View fleet (`vehicles.view`) | yes | yes | yes | yes |  | yes |
| Create and edit vehicles, change status (`vehicles.manage`) | yes |  |  | yes |  |  |
| View reservations (`reservations.view`) | yes | yes | yes |  |  |  |
| Create and change reservations (`reservations.manage`) | yes | yes | yes |  |  |  |
| Register and edit customers (`customers.manage`) | yes | yes | yes |  |  |  |
| Process vehicle handovers and returns (`handover.process`) | yes | yes |  |  |  |  |
| View payments (`payments.view`) | yes |  |  |  | yes |  |
| Record payments and issue receipts (`payments.record`) |  |  | yes |  |  |  |
| Record and edit expenses (`expenses.manage`) | yes |  |  |  | yes |  |
| View reports (`reports.view`) | yes |  |  |  | yes |  |
| Manage maintenance records (`maintenance.manage`) | yes |  |  | yes |  | yes |
| Manage salaries and payroll (`payroll.manage`) |  |  |  |  |  |  |
| Manage extras and pricing rules (`pricing.manage`) |  |  |  |  |  |  |
| Manage services and QR catalogues (`services.manage`) | yes |  |  |  |  |  |
| Approve and process refunds (`refunds.manage`) | yes |  |  |  |  |  |
| Withdraw money and view withdrawals (`withdrawals.manage`) | yes |  |  |  |  |  |
| Deduct from and release security deposits, resolve disputes (`deposits.manage`) | yes |  |  |  |  |  |
| Answer support tickets (`support.manage`) | yes | yes |  |  |  |  |
| Reply to and hide reviews (`reviews.manage`) | yes |  |  |  |  |  |

A company administrator can grant a staff member extra permissions individually. Every check is made by the
server (`backend/apps/accounts/rbac.py`); the screens only hide what would be refused.

## Rules beyond the table
- A cashier sees only their own payments, receipts, refunds and shifts.
- Salary figures are visible to company administrators, accountants and holders of `payroll.manage`.
- Nobody can authorise changes to their own cash drawer.
- Suspending a company blocks all of its users at once.
- Only the company administrator changes company settings and the logo, pays for the plan and reads the company's
  audit log.
