"""
Fiscal Monitor Analysis Demo
"""

# %% SETUP
import os
from dotenv import load_dotenv
from google import genai
import textwrap

load_dotenv()
client = genai.Client(api_key=os.getenv("GOOGLE_API_KEY"))


# %% LOAD DATA
with open("../data/aggregated/LIDC_2025.txt", "r", encoding="utf-8") as f:
    fiscal_data = f.read()


# %% SEND REQUEST
prompt_1 = """You must rely **only** on the supplied fiscal extracts. Do **not** use outside knowledge, historical data, or unstated assumptions. Follow these rules before producing the analysis:
- Cite every finding with the relevant country (and year/report date) from the extract; keep all figures exactly as stated in the text.
- If the extracts do not cover a point that the question asks for, respond with "Not covered in source". Do not infer or guess.
- Structure the answer into clearly labelled sections that mirror the requested items.
- Conclude with a **Source Coverage** section that lists each country extract used and the insight(s) drawn from it.

Now analyze fiscal developments in emerging market countries excluding China over the past 12 months. Focus on:
1. Dominant fiscal policy stance (consolidation, neutral, expansionary) and what's driving it
2. Common pressures: debt service costs, subsidy spending, social spending demands, revenue challenges
3. Notable fiscal adjustments or reforms being implemented
4. Regional patterns
5. Differentiation by commodity exporters vs importers if relevant

Present findings with specific country examples and numbers where available, adhering to the rules above.

---

FISCAL EXTRACTS:

""" + fiscal_data

prompt_2 = """You must rely **only** on the supplied fiscal extracts. Do **not** use outside knowledge, historical data, or unstated assumptions. Follow these rules before producing the analysis:
- Cite every finding with the relevant country (and year/report date) from the extract; keep all figures exactly as stated in the text.
- If the extracts do not cover a point that the question asks for, respond with "Not covered in source". Do not infer or guess.
- Structure the answer into clearly labelled sections that mirror the requested items.
- Conclude with a **Source Coverage** section that lists each country extract used and the insight(s) drawn from it.

Now analyze the impact of declining official development assistance (ODA) flows in low-income countries. Focus on:
1. Which countries mention reductions or declines in ODA/donor aid/grants
2. Economic impact: effects on growth, external balances, reserve levels, foreign exchange availability
3. Fiscal impact: budget financing gaps, expenditure adjustments, revenue mobilization pressures, debt dynamics
4. Government policy responses: domestic revenue mobilization efforts, expenditure reallocation, alternative financing sources, reform measures

Present findings with specific country examples and numbers where available, adhering to the rules above.

---

FISCAL EXTRACTS:

""" + fiscal_data

response = client.models.generate_content(
    model="gemini-2.5-pro",
    contents=prompt_2
)


# %% DISPLAY RESULTS

# Wrap text to 100 characters for better readability
lines = response.text.split('\n')
for line in lines:
    if line.strip():  # If line has content
        wrapped = textwrap.fill(line, width=100, break_long_words=False, break_on_hyphens=False)
        print(wrapped)
    else:  # Preserve empty lines
        print()
# %%
