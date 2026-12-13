# MediStock Frontend

A responsive HTML, CSS and JavaScript pharmacy inventory demo.

## Run locally
1. Open the `MediStock_Frontend` folder in VS Code.
2. Right-click `index.html` and choose **Open with Live Server**. You can also open `index.html` directly in a browser.
3. Sign in with the demo credentials or choose **Sign up** to create a browser-local account:
   - Username: `yuva`
   - Password: `9121529200`

## Included screens
- Light and dark themes with a saved preference
- Pharmacist sign-in, browser-local signup, and dashboard
- Add, edit, search and delete medicines
- Inventory filters and CSV exports for inventory and reports
- Dashboard alerts for low stock and medicines expiring within 30 days
- Download and restore JSON backups of medicines, reports, and archived products
- Local inventory assistant for summaries, stock/expiry queries, and confirmed stock changes/deletions
- Expiry alerts and archive/restore
- Generate and view reports
- Pharmacist profile and logout

## Notes
- This is a frontend-only demo; Flask and an API are not required.
- Local accounts are saved in this browser; passwords are salted and hashed, but client-side accounts are not secure authentication and do not sync across browsers or devices.
- New usernames must be 3-24 characters (letters, numbers, `.`, `_`, `-`); passwords must be at least 8 characters.
- The demo account remains available. Local account passwords cannot be recovered; there is no server-side password reset.
- The inventory assistant is rule-based, not a generative AI model. It runs locally, sends no inventory data to an AI service, and does not provide medical advice.
- Assistant stock changes and deletions require confirmation.
- Try assistant questions such as `summary`, `low stock`, `expiry alerts`, or `Paracetamol`. Supported changes include `set stock Paracetamol to 12` and `delete Paracetamol`; review each confirmation before it changes inventory.
- Medicine inventory and reports are saved in the browser's `localStorage`.
- The light/dark theme preference is also saved in this browser.
- Google Fonts is used when internet access is available; system sans-serif fonts are the fallback.
