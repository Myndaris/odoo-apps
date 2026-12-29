# Free Odoo apps for websites and online shops

Eight free modules for the Odoo website and eCommerce, made by [Myndaris](https://myndaris.com). This branch is for **Odoo 19.0**; there is one branch for each version: `18.0`, `19.0` and `20.0`.

| Module | What it does |
| --- | --- |
| [Opening Hours & Holidays](myndaris_business_hours) | Show if you are open now, your weekly hours and your closing dates on your website |
| [Contact Buttons WhatsApp](myndaris_contact_buttons) | Floating WhatsApp, phone and email buttons for your website, with opening hours |
| [Cookie Consent Banner](myndaris_cookie_consent) | Cookie banner by category that blocks trackers and embedded content until the visitor accepts |
| [Free Shipping Bar](myndaris_free_shipping_bar) | Show in the cart how much is left to get free shipping, using the amounts of your delivery methods |
| [EU Legal Guarantee Notice](myndaris_legal_guarantee_notice) | Show the official EU notice on the legal guarantee and the GARAN label in your online shop |
| [Lowest Price in 30 Days](myndaris_lowest_price) | Record the online prices and show the lowest price of the last 30 days next to the price reductions |
| [Shop Holiday Mode](myndaris_shop_vacation) | Close your online shop between two dates, or keep selling and tell customers that orders ship when you are back |
| [Withdrawal Button](myndaris_withdrawal_button) | Let online customers withdraw from a contract in two steps, with an email acknowledgement |

## Installation

1. Download this branch and copy the folders of the modules you want into your addons path.
2. Restart Odoo, turn on the developer mode and choose **Apps > Update Apps List**.
3. Search for the module by its name and activate it.
4. Configure it in **Website > Configuration > Settings**.

Each module works on its own, and all of them can be installed together. English and Spanish are included. They do not depend on external services.

The modules that deal with legal obligations are technical tools, not legal advice.

## Tests

Every module has automated tests. To run the tests of one module:

```bash
odoo -d test_database -i myndaris_lowest_price --test-tags /myndaris_lowest_price --stop-after-init
```

## Problems and suggestions

Open an issue in this repository and say which version of Odoo and which module you use.

## License

[LGPL-3](LICENSE).
