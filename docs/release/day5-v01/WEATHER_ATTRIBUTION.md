# Weather attribution in the Day 5 dashboard

The standard operational V07 setup adds the four native Weather attribution cards with the three operational questions. Use these steps for an explicitly selected manual reproduction or to verify an existing deployment. Confirm the credits are absent before adding any manually.

1. Open **GB Carbon Weather Day 5** in Metabase and choose **Edit dashboard**.
2. From **Add a heading or text box**, select **Text**. Insert a full-width, two-row Text card immediately above each of these sections:
   - The modeled wind-speed and sunshine-duration figures. Wind direction is part of this Weather section.
   - The wind-share and modeled-wind paired figures. Include the adjacent solar-share and sunshine paired figure in this section.
   - The requested-window coverage table, which includes Weather coverage.
   - The Wind and Solar pair-coverage tables.
3. Enter the following Markdown in each Text card.

```markdown
Weather data by [Open-Meteo](https://open-meteo.com/) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). Project transformations include UTC alignment, selection, aggregation and pairing where applicable.
```

4. Save the dashboard and reload it. Confirm the nearby text is visible, the Open-Meteo link points to https://open-meteo.com/ and the license link points to https://creativecommons.org/licenses/by/4.0/. Keep the existing question descriptions. The saved dashboard contains 18 analytical placements, three filters and four attribution Text cards.
5. Apply the same linked attribution as a nearby caption to Weather figures and tables used in any report or export.
