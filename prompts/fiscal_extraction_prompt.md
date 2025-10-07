# Fiscal Extraction Prompt

You are analyzing an IMF Article IV Staff Report. Extract content relevant to fiscal analysis for the IMF Fiscal Monitor from this report, following these guidelines:

## Priority 1 – Always Include

Extract as much as possible and preserve details.

- Fiscal policy section of the report (include paragraph numbers)
- Fiscal stance, recent fiscal measures, deficit and primary balance (levels, trends, projections)
- Public debt levels and trajectory
- Revenue and expenditure developments
- Fiscal risks explicitly identified by IMF staff
- Fiscal policy recommendations from IMF

## Priority 2 – Include Summary

Extract key points and keep them concise.

- Debt sustainability analysis results
- Economic growth projections (as they affect fiscal revenues)
- Inflation outlook (affects nominal revenues/spending)
- Interest rate and financial conditions (affect debt service)
- External sector developments (if they have fiscal implications)
- Commodity price exposure (if fiscally significant)
- Political economy constraints on fiscal policy
- Social/distributional pressures affecting spending

## Priority 3 – Exclude

- Monetary policy details (unless directly fiscal)
- Financial sector regulation
- Structural reforms unrelated to fiscal policy
- Detailed sectoral analysis
- Historical background beyond last 2 years

## Formatting Requirements

- For full extractions, cite the paragraph numbers
- Preserve specific numbers, dates, and projections
- When summarizing Priority 2 content, keep to 1–2 sentences per topic
- Target output length: 1000–1200 words, or 2–3 pages per country report

## Important Notes

Preserve the IMF's language and framing when discussing risks and recommendations. Include specific fiscal numbers (deficit as % of GDP, debt levels, etc.) whenever mentioned.

---

**Article IV Report Text**

```
{text_content}
```

