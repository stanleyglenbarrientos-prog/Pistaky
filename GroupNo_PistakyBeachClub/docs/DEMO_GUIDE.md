# Demo guide and team plan

Every member must be able to explain the code (the rubric gives 0 for code a member cannot explain), so read the "Be ready to explain" table together before the demo.

## 4-week plan (matches the rubric milestones)

| Week | Goal | Files |
|---|---|---|
| 1 Planning | Group formed, topic = Pistaky Beach Club, draft UML | `docs/class_diagram.*` |
| 2 Core classes | `Record`/`Staff` abstract classes, concrete subclasses with private attributes, working Create and Read | `models.py`, `managers.py` |
| 3 Full features | Update, Delete, search, file save/load, custom exceptions, validation, permissions | `storage.py`, `exceptions.py`, `service.py` |
| 4 Finish | Web pages, testing, README, docstrings, final UML, demo | `web/`, `tests/`, `README.md` |

Suggested split for 3 members: **A** models + exceptions; **B** managers + storage + service; **C** web pages + tests + docs. Commit often so the history shows fair sharing.

## Live demo script (about 8 minutes)

1. **Customer:** open `/order`, add 2 Red Sunset with the + buttons (live summary), pick table T05 and "Any available server", choose **Pay online**, send.
2. **Online payment:** on the pay page try a bad card number (error), then the demo card `4242 4242 4242 4242`. Show the tracking page with "Payment received".
3. **Error handling:** order 99 Gin Tonic (stock error), send with no drinks, bad PIN on sign-in.
4. **Cashier** (CSH01 / 1234): the order is in the **online queue**. Try confirming an unpaid online order (blocked), then confirm the paid one, mark ready, reassign the server, set a server off duty on the server board.
5. **Cash:** place a second order with **Pay cash**; on its detail page press *Cash received*.
6. **Server** (SRV01 / 1111, private window): only their own orders show. Mark the ready order served. Open `/manage/menu` to show it is blocked.
7. **CRUD:** add a menu item, try a duplicate ID, edit the price, search, delete (confirmation page).
8. **Files:** show `data/orders.json`, stop and restart the server: data is still there. Corrupt a file on purpose to show it is set aside and rebuilt.
9. **Reports:** daily and monthly totals split by cash and online, export CSV.

## Be ready to explain

| Question | Answer and location |
|---|---|
| Where is abstraction? | `Record`, `Staff`, `Repository`, `BaseManager` use `ABC` + `@abstractmethod`. `ClubService` hides all logic from the web pages. You cannot create `Record()` or `Staff()` (see `test_abstract_classes_cannot_be_created`). |
| Where is encapsulation? | `models.py`: `self.__price` with `@price.setter` calling `clean_number`. `Staff.pin` is write-only and stores a salted hash. |
| Why are Server and Cashier different classes? | Both inherit `Staff`; each overrides `role` and `permissions()` (polymorphism). `ClubService.require()` checks permissions, so a server cannot reach cashier features. |
| How does CRUD avoid repeated code? | One `BaseManager` and one `web/entities.py` config drive menu, tables and staff. |
| How is online payment enforced? | `Order.move_to()` refuses *Confirmed* while `awaiting_payment`; `ClubService.pay_online()` validates the channel and number (Luhn check for cards) and stores only the last 4 digits. |
| Where are exceptions used? | Custom classes in `exceptions.py`; raised by setters and services; `try/except/else/finally` in `storage.py`; caught in `web/server.py`. |
| How does file processing work? | `JsonRepository.load/save` with `with open()`, auto-create, corrupt-file quarantine, atomic write. |
| Why a manager and a service? | Managers handle one record type; the service combines them for business rules (stock, server choice, payments, reports). |

## Submission checklist

- [ ] ZIP named `GroupNo_ProjectTitle.zip` (rename `GroupNo` to your group number)
- [ ] Source code, `data/` with 10+ records, README, `docs/class_diagram.png` or `.pdf`
- [ ] Each member submits their own peer evaluation form
- [ ] Update `docs/make_class_diagram.py` and re-run it if you change any class

## Extra demo steps for v2 (owner site, history, phone)

10. **Phone:** open the site on a phone (same Wi-Fi, `--host 0.0.0.0`), place an order, open **My orders**: the order is there with its timeline.
11. **Owner:** run `python main.py --owner-port 8001`. Show that `:8000/owner/login` is 404 but `:8001/owner/login` works. Sign in OWN01 / owner-demo-123.
12. **Accept** a pending order, record cash, then **Void** it with a reason: show stock returned, "refund due", and that it left **Today's sales**. Open **All sales** and export the CSV.
13. **Security:** 5 wrong PINs show the lockout; a cashier cannot open `/owner`; a cashier has no Void button.
Be ready to explain: `Owner(Staff)` overrides `permissions()` and `_pin_ok()` (polymorphism); `SqliteRepository` is a drop-in `Repository`; `Order.void()` and the `history` list are encapsulated in `Order`.
