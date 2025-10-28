"""
Fiscal Monitor Analysis Demo - Using REST API
This version uses direct HTTP requests instead of the google-genai package
"""

# %% SETUP
import os
from dotenv import load_dotenv
import requests
import textwrap

load_dotenv()
api_key = os.getenv("GOOGLE_API_KEY")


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

# Make REST API call
url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-pro:generateContent?key={api_key}"

payload = {
    "contents": [
        {
            "parts": [
                {"text": prompt_2}
            ]
        }
    ]
}

# Debug: Check payload size
print(f"Prompt length: {len(prompt_2):,} characters")
print(f"Payload size: ~{len(str(payload)):,} bytes")

# Retry logic for handling 504 timeouts
import time
max_retries = 3
retry_delay = 10  # seconds

for attempt in range(max_retries):
    try:
        print(f"\nAttempt {attempt + 1}/{max_retries}...")
        # Increase timeout to 10 minutes
        response = requests.post(url, json=payload, timeout=600)

        # Debug: Check response before parsing JSON
        print(f"Response status code: {response.status_code}")

        if response.status_code == 200:
            response_data = response.json()
            break
        elif response.status_code == 504:
            print(f"Gateway timeout (504). Retrying in {retry_delay} seconds...")
            if attempt < max_retries - 1:
                time.sleep(retry_delay)
                retry_delay *= 2  # Exponential backoff
            else:
                print("Max retries reached. The request is too large or network is too slow.")
                response_data = {"error": "Gateway timeout after retries"}
        else:
            print(f"Response content: {response.text[:500]}")
            response_data = response.json()
            break

    except requests.exceptions.Timeout:
        print(f"Request timeout. Retrying in {retry_delay} seconds...")
        if attempt < max_retries - 1:
            time.sleep(retry_delay)
            retry_delay *= 2
        else:
            print("Max retries reached.")
            response_data = {"error": "Request timeout after retries"}

# Extract the generated text
if "candidates" in response_data and len(response_data["candidates"]) > 0:
    text_output = response_data["candidates"][0]["content"]["parts"][0]["text"]
else:
    text_output = "Error: No response generated"
    print("Full response:", response_data)


# %% DISPLAY RESULTS

# Wrap text to 100 characters for better readability
lines = text_output.split('\n')
for line in lines:
    if line.strip():  # If line has content
        wrapped = textwrap.fill(line, width=100, break_long_words=False, break_on_hyphens=False)
        print(wrapped)
    else:  # Preserve empty lines
        print()
# %%
