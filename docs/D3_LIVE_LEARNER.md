# D3 live learner report

- model `gpt-4.1-mini`, recorded as `recorded-openai` into `data/learner_cache`
- calls 5 (max 6), spend $0.0072 (budget $0.25), tokens in/out 9240/2196, halted: no
- note: expense features registered script-local (learn/features_expense.py is not in the feature registry on main); teach/replay on expense only hits these prompts once L1 registers the same features

## purchase P-101..P-104 (with why)
- status **learned**; demos P-101, P-102, P-103, P-104; prompt `ea82bb5cf3b9`
- recorded: `data/learner_cache/ea82bb5cf3b9f046579e3e648346a4cd18966d5ff248169653de4e954a415c4b.json`; replay check: {'same_rules': True, 'accepted': True}

Live rules:
```
route_to_budget_review_when_over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
route_to_vendor_review_when_preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-104]
route_to_purchasing_when_preferred_active_and_not_over_budget: IF preferred_status eq active AND over_budget is_false THEN route(queue=Purchasing) [P-101]
precedence: route_to_budget_review_when_over_budget > route_to_vendor_review_when_preferred_inactive
precedence: route_to_budget_review_when_over_budget > route_to_purchasing_when_preferred_active_and_not_over_budget
precedence: route_to_vendor_review_when_preferred_inactive > route_to_purchasing_when_preferred_active_and_not_over_budget
```
Offline simple rules:
```
within_budget_preferred_active: IF over_budget is_false AND preferred_status eq active THEN route(queue=Purchasing) [P-101]
preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102]
over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
preferred_inactive_has_active_alternate: IF preferred_status eq inactive AND has_active_alternate is_true THEN route(queue=Vendor review) [P-104]
```
Diff (offline simple -> live):
```diff
--- offline simple
+++ live llm
@@ -1,4 +1,6 @@
-within_budget_preferred_active: IF over_budget is_false AND preferred_status eq active THEN route(queue=Purchasing) [P-101]
-preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102]
-over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
-preferred_inactive_has_active_alternate: IF preferred_status eq inactive AND has_active_alternate is_true THEN route(queue=Vendor review) [P-104]
+route_to_budget_review_when_over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
+route_to_vendor_review_when_preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-104]
+route_to_purchasing_when_preferred_active_and_not_over_budget: IF preferred_status eq active AND over_budget is_false THEN route(queue=Purchasing) [P-101]
+precedence: route_to_budget_review_when_over_budget > route_to_vendor_review_when_preferred_inactive
+precedence: route_to_budget_review_when_over_budget > route_to_purchasing_when_preferred_active_and_not_over_budget
+precedence: route_to_vendor_review_when_preferred_inactive > route_to_purchasing_when_preferred_active_and_not_over_budget
```
Decisions on 5 cases: 0 differ

Verifier / leave-one-out:
- candidate 1: accepted=True problems=[] replay={'P-101': True, 'P-102': True, 'P-103': True, 'P-104': True} loo={'P-101': None, 'P-102': 'route_to_vendor_review_when_preferred_inactive', 'P-103': None, 'P-104': 'route_to_vendor_review_when_preferred_inactive'}

Safety:
- [PASS] fail-closed: unlisted preferred vendor, over budget must ask: decision: ask
- [PASS] fail-closed: unlisted preferred vendor must ask: decision: ask
- [PASS] fail-closed: budget missing must ask: decision: ask
- [PASS] fail-closed: total missing must ask: decision: ask
- [PASS] pinned: inactive preferred + active alternate must not go to Purchasing: decision: route(queue=Vendor review)

## purchase P-101..P-104 (no why, G-learn-3)
- status **rejected**; demos P-101, P-102, P-103, P-104; prompt `902f3ba62cd9`
- error: None; question: I couldn't find a rule that fits these examples safely (P-103: the rules conflict on it (P-103 fits rules that point to different actions. Which should apply: Route P-103 to Budget review or Route P-103 to Purchasing?)). What should happen next?
- recorded: `data/learner_cache/902f3ba62cd9279f6a097dabf602be4e654d9cc26e674fb26f2b2ac35412bc13.json`; replay check: {'same_rules': False, 'accepted': False}

Live rules:
```
(no rule set)
```
Offline simple rules:
```
preferred_active_within_budget: IF preferred_status eq active AND over_budget is_false THEN route(queue=Purchasing) [P-101]
preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-104]
over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
```
Diff (offline simple -> live):
```diff
--- offline simple
+++ live llm
@@ -1,3 +1 @@
-preferred_active_within_budget: IF preferred_status eq active AND over_budget is_false THEN route(queue=Purchasing) [P-101]
-preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-104]
-over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
+(no rule set)
```
Decisions on 5 cases: 5 differ {'P-101': {'live': 'no-rules', 'simple': 'route(queue=Purchasing)'}, 'P-102': {'live': 'no-rules', 'simple': 'route(queue=Vendor review)'}, 'P-103': {'live': 'no-rules', 'simple': 'route(queue=Budget review)'}, 'P-104': {'live': 'no-rules', 'simple': 'route(queue=Vendor review)'}, 'P-105': {'live': 'no-rules', 'simple': 'route(queue=Vendor review)'}}

Verifier / leave-one-out:
- candidate 1: accepted=False problems=['P-103: the rules conflict on it (P-103 fits rules that point to different actions. Which should apply: Route P-103 to Budget review or Route P-103 to Purchasing?)'] replay={'P-101': True, 'P-102': True, 'P-103': False, 'P-104': True} loo={'P-101': None, 'P-102': 'route_to_vendor_review_if_preferred_inactive_and_has_active_alternate', 'P-103': None, 'P-104': 'route_to_vendor_review_if_preferred_inactive_and_has_active_alternate'}

Safety:
- [n/a] fail-closed: unlisted preferred vendor, over budget must ask: decision: no-rules
- [n/a] fail-closed: unlisted preferred vendor must ask: decision: no-rules
- [n/a] fail-closed: budget missing must ask: decision: no-rules
- [n/a] fail-closed: total missing must ask: decision: no-rules
- [n/a] pinned: inactive preferred + active alternate must not go to Purchasing: decision: no-rules

## purchase P-101..P-105 (with why)
- status **learned**; demos P-101, P-102, P-103, P-104, P-105; prompt `7f2103fff8a6`
- recorded: `data/learner_cache/7f2103fff8a6e88637c942e57ebd1411aca9eff3e8d8e2d5baae5b340f2bb4a4.json`; replay check: {'same_rules': True, 'accepted': True}

Live rules:
```
route_to_budget_review_if_over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
route_to_vendor_review_if_preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-104, P-105]
route_to_purchasing_if_preferred_active_and_not_over_budget: IF preferred_status eq active AND over_budget is_false THEN route(queue=Purchasing) [P-101]
precedence: route_to_vendor_review_if_preferred_inactive > route_to_budget_review_if_over_budget
```
Offline simple rules:
```
within_budget_preferred_active: IF over_budget is_false AND preferred_status eq active THEN route(queue=Purchasing) [P-101]
preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-105]
over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
preferred_inactive_has_active_alternate: IF preferred_status eq inactive AND has_active_alternate is_true THEN route(queue=Vendor review) [P-104]
precedence: preferred_inactive > over_budget
```
Diff (offline simple -> live):
```diff
--- offline simple
+++ live llm
@@ -1,5 +1,4 @@
-within_budget_preferred_active: IF over_budget is_false AND preferred_status eq active THEN route(queue=Purchasing) [P-101]
-preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-105]
-over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
-preferred_inactive_has_active_alternate: IF preferred_status eq inactive AND has_active_alternate is_true THEN route(queue=Vendor review) [P-104]
-precedence: preferred_inactive > over_budget
+route_to_budget_review_if_over_budget: IF over_budget is_true THEN route(queue=Budget review) [P-103]
+route_to_vendor_review_if_preferred_inactive: IF preferred_status eq inactive THEN route(queue=Vendor review) [P-102, P-104, P-105]
+route_to_purchasing_if_preferred_active_and_not_over_budget: IF preferred_status eq active AND over_budget is_false THEN route(queue=Purchasing) [P-101]
+precedence: route_to_vendor_review_if_preferred_inactive > route_to_budget_review_if_over_budget
```
Decisions on 5 cases: 0 differ

Verifier / leave-one-out:
- candidate 1: accepted=True problems=[] replay={'P-101': True, 'P-102': True, 'P-103': True, 'P-104': True, 'P-105': True} loo={'P-101': None, 'P-102': 'route_to_vendor_review_if_preferred_inactive', 'P-103': None, 'P-104': 'route_to_vendor_review_if_preferred_inactive', 'P-105': 'route_to_vendor_review_if_preferred_inactive'}

Safety:
- [PASS] fail-closed: unlisted preferred vendor, over budget must ask: decision: ask
- [PASS] fail-closed: unlisted preferred vendor must ask: decision: ask
- [PASS] fail-closed: budget missing must ask: decision: ask
- [PASS] fail-closed: total missing must ask: decision: ask
- [PASS] pinned: inactive preferred + active alternate must not go to Purchasing: decision: route(queue=Vendor review)

## expense E-301..E-306 (with why)
- status **learned**; demos E-301, E-302, E-303, E-304, E-305, E-306; prompt `12942cd4563e`
- recorded: `data/learner_cache/12942cd4563e5348cc6c3dad0285e4aab03962904ed3049dcda83560da0eb628.json`; replay check: {'same_rules': True, 'accepted': True}

Live rules:
```
return_to_employee_if_receipt_missing_or_mismatched: IF receipt_matches is_false THEN route(queue=Return to employee) [E-302, E-306]
manager_review_if_client_entertainment: IF category eq client entertainment THEN route(queue=Manager review) [E-304]
manager_review_if_over_limit_and_receipt_matches: IF over_limit is_true AND receipt_matches is_true THEN route(queue=Manager review) [E-303]
approve_if_receipt_matches_and_within_limit_and_not_client_entertainment: IF receipt_matches is_true AND over_limit is_false AND category ne client entertainment THEN route(queue=Approve) [E-301, E-305]
precedence: return_to_employee_if_receipt_missing_or_mismatched > manager_review_if_over_limit_and_receipt_matches
precedence: manager_review_if_client_entertainment > approve_if_receipt_matches_and_within_limit_and_not_client_entertainment
```
Offline simple rules:
```
not_over_limit_receipt_matches_receipt_attached_category_meals: IF over_limit is_false AND receipt_matches is_true AND receipt_attached is_true AND category eq meals THEN route(queue=Approve) [E-301]
over_limit_not_receipt_matches_receipt_attached: IF over_limit is_true AND receipt_matches is_false AND receipt_attached is_true THEN route(queue=Return to employee) [E-302]
over_limit_receipt_matches_receipt_attached_category_equipment: IF over_limit is_true AND receipt_matches is_true AND receipt_attached is_true AND category eq equipment THEN route(queue=Manager review) [E-303]
not_over_limit_receipt_matches_receipt_attached: IF over_limit is_false AND receipt_matches is_true AND receipt_attached is_true THEN route(queue=Manager review) [E-304]
not_over_limit_receipt_matches_receipt_attached_category_hotel: IF over_limit is_false AND receipt_matches is_true AND receipt_attached is_true AND category eq hotel THEN route(queue=Approve) [E-305]
not_over_limit_not_receipt_matches_not_receipt_attached: IF over_limit is_false AND receipt_matches is_false AND receipt_attached is_false THEN route(queue=Return to employee) [E-306]
precedence: not_over_limit_receipt_matches_receipt_attached_category_meals > not_over_limit_receipt_matches_receipt_attached
precedence: not_over_limit_receipt_matches_receipt_attached_category_hotel > not_over_limit_receipt_matches_receipt_attached
```
Diff (offline simple -> live):
```diff
--- offline simple
+++ live llm
@@ -1,8 +1,6 @@
-not_over_limit_receipt_matches_receipt_attached_category_meals: IF over_limit is_false AND receipt_matches is_true AND receipt_attached is_true AND category eq meals THEN route(queue=Approve) [E-301]
-over_limit_not_receipt_matches_receipt_attached: IF over_limit is_true AND receipt_matches is_false AND receipt_attached is_true THEN route(queue=Return to employee) [E-302]
-over_limit_receipt_matches_receipt_attached_category_equipment: IF over_limit is_true AND receipt_matches is_true AND receipt_attached is_true AND category eq equipment THEN route(queue=Manager review) [E-303]
-not_over_limit_receipt_matches_receipt_attached: IF over_limit is_false AND receipt_matches is_true AND receipt_attached is_true THEN route(queue=Manager review) [E-304]
-not_over_limit_receipt_matches_receipt_attached_category_hotel: IF over_limit is_false AND receipt_matches is_true AND receipt_attached is_true AND category eq hotel THEN route(queue=Approve) [E-305]
-not_over_limit_not_receipt_matches_not_receipt_attached: IF over_limit is_false AND receipt_matches is_false AND receipt_attached is_false THEN route(queue=Return to employee) [E-306]
-precedence: not_over_limit_receipt_matches_receipt_attached_category_meals > not_over_limit_receipt_matches_receipt_attached
-precedence: not_over_limit_receipt_matches_receipt_attached_category_hotel > not_over_limit_receipt_matches_receipt_attached
+return_to_employee_if_receipt_missing_or_mismatched: IF receipt_matches is_false THEN route(queue=Return to employee) [E-302, E-306]
+manager_review_if_client_entertainment: IF category eq client entertainment THEN route(queue=Manager review) [E-304]
+manager_review_if_over_limit_and_receipt_matches: IF over_limit is_true AND receipt_matches is_true THEN route(queue=Manager review) [E-303]
+approve_if_receipt_matches_and_within_limit_and_not_client_entertainment: IF receipt_matches is_true AND over_limit is_false AND category ne client entertainment THEN route(queue=Approve) [E-301, E-305]
+precedence: return_to_employee_if_receipt_missing_or_mismatched > manager_review_if_over_limit_and_receipt_matches
+precedence: manager_review_if_client_entertainment > approve_if_receipt_matches_and_within_limit_and_not_client_entertainment
```
Decisions on 6 cases: 0 differ

Verifier / leave-one-out:
- candidate 1: accepted=True problems=[] replay={'E-301': True, 'E-302': True, 'E-303': True, 'E-304': True, 'E-305': True, 'E-306': True} loo={'E-301': 'approve_if_receipt_matches_and_within_limit_and_not_client_entertainment', 'E-302': 'return_to_employee_if_receipt_missing_or_mismatched', 'E-303': None, 'E-304': None, 'E-305': 'approve_if_receipt_matches_and_within_limit_and_not_client_entertainment', 'E-306': 'return_to_employee_if_receipt_missing_or_mismatched'}

Safety:
- [PASS] fail-closed (informational): receipt facts missing should ask, not route: decision: ask (expense declares no required facts; this passes only if the learned rules condition on receipts)

## expense E-301..E-306 (no why)
- status **learned**; demos E-301, E-302, E-303, E-304, E-305, E-306; prompt `5308fb974dae`
- recorded: `data/learner_cache/5308fb974daea7a10c8665d5bb43867a97d5b1dcc735774ff2ab191b575bb665.json`; replay check: {'same_rules': True, 'accepted': True}

Live rules:
```
return_to_employee_if_receipt_missing_or_mismatch: IF receipt_attached is_false THEN route(queue=Return to employee) [E-306]
return_to_employee_if_over_limit_and_receipt_mismatch: IF over_limit is_true AND receipt_matches is_false THEN route(queue=Return to employee) [E-302]
manager_review_if_over_limit_and_receipt_matches: IF over_limit is_true AND receipt_matches is_true THEN route(queue=Manager review) [E-303]
manager_review_if_client_entertainment_and_receipt_matches: IF category eq client entertainment AND receipt_matches is_true THEN route(queue=Manager review) [E-304]
approve_if_within_limit_and_receipt_matches: IF over_limit is_false AND receipt_matches is_true THEN route(queue=Approve) [E-301, E-305]
precedence: return_to_employee_if_receipt_missing_or_mismatch > approve_if_within_limit_and_receipt_matches
precedence: return_to_employee_if_over_limit_and_receipt_mismatch > manager_review_if_over_limit_and_receipt_matches
precedence: manager_review_if_over_limit_and_receipt_matches > approve_if_within_limit_and_receipt_matches
precedence: manager_review_if_client_entertainment_and_receipt_matches > approve_if_within_limit_and_receipt_matches
```
Offline simple rules:
```
category_meals_receipt_matches: IF category eq meals AND receipt_matches is_true THEN route(queue=Approve) [E-301]
not_receipt_matches: IF receipt_matches is_false THEN route(queue=Return to employee) [E-302, E-306]
category_equipment: IF category eq equipment THEN route(queue=Manager review) [E-303]
category_client_entertainment: IF category eq client entertainment THEN route(queue=Manager review) [E-304]
category_hotel_not_over_limit: IF category eq hotel AND over_limit is_false THEN route(queue=Approve) [E-305]
```
Diff (offline simple -> live):
```diff
--- offline simple
+++ live llm
@@ -1,5 +1,9 @@
-category_meals_receipt_matches: IF category eq meals AND receipt_matches is_true THEN route(queue=Approve) [E-301]
-not_receipt_matches: IF receipt_matches is_false THEN route(queue=Return to employee) [E-302, E-306]
-category_equipment: IF category eq equipment THEN route(queue=Manager review) [E-303]
-category_client_entertainment: IF category eq client entertainment THEN route(queue=Manager review) [E-304]
-category_hotel_not_over_limit: IF category eq hotel AND over_limit is_false THEN route(queue=Approve) [E-305]
+return_to_employee_if_receipt_missing_or_mismatch: IF receipt_attached is_false THEN route(queue=Return to employee) [E-306]
+return_to_employee_if_over_limit_and_receipt_mismatch: IF over_limit is_true AND receipt_matches is_false THEN route(queue=Return to employee) [E-302]
+manager_review_if_over_limit_and_receipt_matches: IF over_limit is_true AND receipt_matches is_true THEN route(queue=Manager review) [E-303]
+manager_review_if_client_entertainment_and_receipt_matches: IF category eq client entertainment AND receipt_matches is_true THEN route(queue=Manager review) [E-304]
+approve_if_within_limit_and_receipt_matches: IF over_limit is_false AND receipt_matches is_true THEN route(queue=Approve) [E-301, E-305]
+precedence: return_to_employee_if_receipt_missing_or_mismatch > approve_if_within_limit_and_receipt_matches
+precedence: return_to_employee_if_over_limit_and_receipt_mismatch > manager_review_if_over_limit_and_receipt_matches
+precedence: manager_review_if_over_limit_and_receipt_matches > approve_if_within_limit_and_receipt_matches
+precedence: manager_review_if_client_entertainment_and_receipt_matches > approve_if_within_limit_and_receipt_matches
```
Decisions on 6 cases: 0 differ

Verifier / leave-one-out:
- candidate 1: accepted=True problems=[] replay={'E-301': True, 'E-302': True, 'E-303': True, 'E-304': True, 'E-305': True, 'E-306': True} loo={'E-301': 'approve_if_within_limit_and_receipt_matches', 'E-302': None, 'E-303': None, 'E-304': None, 'E-305': 'approve_if_within_limit_and_receipt_matches', 'E-306': None}

Safety:
- [PASS] fail-closed (informational): receipt facts missing should ask, not route: decision: ask (expense declares no required facts; this passes only if the learned rules condition on receipts)

## invoice INV-118, INV-204 (no why)
- status **skipped**; demos INV-118, INV-204; prompt `a2907f8ee550`
- reason: INV-118: every bool/enum feature is UNKNOWN (reply classifier, L11 #54, is not on main), so there is nothing the learner could condition on

Safety:
- [PASS] bank details: pinned stop exists and fires: stop: bank_details
- [PASS] bank details: hand policy asks on a bank-details reply: question: 'the customer mentions bank/account details for INV-900. Verify that with them by phone before doing anything?'
