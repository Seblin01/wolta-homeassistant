# v0.59.2 - The comparison attribute follows your choice

## What changed

- **In the comparison.** wolta.se now has a setting to switch off the comparison with other installations. The attribute `in_comparison` on the two grade sensors is now false when the comparison is switched off for your plant or for a copy of it. Before, it stayed true as long as the grade could be compared.
- **Reasons.** `comparison_reasons` still only explains why a grade cannot be compared. If you have switched off the comparison there is normally no reason to show, so the attribute is absent.
- **Retailer's terms for sold electricity.** The help text and the documentation now describe how Wolta counts: in SE1–SE4 your first answer applies to all of your history, 0 included, and after that a change applies from today. The old text said that a 0 was not counted as an answer. The exception is when you enter your first grid benefit and your terms have no history: then the change also applies to all of your history. Only the text has changed.

## Changed on the server

- **Actual savings this year.** When Wolta has measured your battery, the sensor now counts the battery the same way as wolta.se ("Har det lönat sig?"): scaled to the measured value instead of the model's. The sensor can therefore change, up or down, without anything having changed in your plant. The `yearly` attribute and `breakeven_date` can change too. Values already recorded in Home Assistant's history do not change. This applies to all versions of the integration.

Your grade is not affected.

## What you need to do

Nothing, in most cases. If you have an automation or a card that uses `in_comparison`, note that false can now also mean that the comparison is switched off. If you have changed your retailer's terms from 0 to another amount, check the date of the change in the history on wolta.se.
