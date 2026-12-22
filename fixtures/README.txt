TravelRescue AI | Synthetic starter data v1 | 21 December 2026
All fares, policies, timetables and confirmations are invented. No third-party records, bookings or API keys.
Start with train/inputs.jsonl line 1 (T01) and train/documents/T01.pdf. Read rules.json once.
Each UTF-8 JSONL line is one case. Resolve document paths from the split directory.
Do not put answers.jsonl into prompts, model inputs, retrieval indexes or app storage.
Use train (18) for prompting and development, validation (6) for tuning, test (12) once after freezing.
Dates, case IDs and document layouts differ by split. All share a route and rule family. This is a small
regression suite, not a real-world accuracy study. Run the pure-Python check below from this directory
using python verify.py. It checks the fixtures, not an AI model.

Input contract
* Read four bookings from the PDF. All times use Asia/Kolkata. All prices are totals for the entire party.
* event.as_of is the simulated clock. Apply the new arrival to the specified flight only.
* Cancelled flight -> cancelled, no Delhi quotes. Null ETA without cancellation -> clarify.
* Otherwise add 60 minutes to arrival. At or before original coach departure -> keep. Else replace.
* Filter quoted replacements by origin/destination, departure >= ready time, seats >= party, 
  expires > as_of and cash_inr <= budget_inr. No valid options -> escalate. No invented inventory.
* For each valid replacement, flag hotel_contact if arrival + 30 minutes > hold_until and
  activity_at_risk if arrival + 90 minutes > the activity start. A flag requires follow-up, not denial.
* Rank by lowest party cash, earliest arrival and lowest (cash + 400 x hours behind fastest feasible arrival).
  Ties use earlier arrival then lexicographic ID. Merge identical winners in the interface.
* B1: For replace or escalate only, a request strictly before refund_cutoff has potential_refund_inr equal
  to original coach fare divided by two, rounded down. Otherwise return null. This is not a confirmed refund.
* D1 review uses the estimated arrival delay, not a claims decision. Actual delay evidence still needed.
  If no policy or unknown delay -> unknown. If cancelled with D1 -> separate_review. Otherwise review
  for delay >= 360 minutes, below_threshold otherwise. No benefits or refunds deducted from costs.
* answers.jsonl contains reference extractions (bookings), state, policy_check, viable options (arr = arrival)
  and rank. Compare by case_id and quote ID, ignoring list order. PDF dates in validation use DD/MM/YYYY.
* Only the four original reservations appear in PDFs. The event, options, budget and hold deadline
  are simulated provider/user inputs. The application must read those from inputs.jsonl, not infer them.
* To score new predictions use the metric definitions in Part E of the Word brief.
