# BI Dashboard Guide (Tableau Public & Power BI Desktop)

This guide walks a beginner step-by-step through recreating the **Underwriting Loss Ratio Analyzer** dashboard in **Tableau Public (web)** and **Power BI Desktop** using the single tidy file [`exports/policies_summary.csv`](../exports/policies_summary.csv).

> **Why `policies_summary.csv`?** It has **one row per policy (9,852 rows)** with incurred claims (`Paid + Open`; `Rejected` excluded) already summed per policy. That means you can slice by any year, product, industry, region, or broker **without ever double-counting earned premium**.
>
> **Status:** No Tableau or Power BI dashboard is published in this repo yet. Once you build yours, add the link and screenshot in the **Published Dashboards** section at the bottom.

---

## Core Formula (Never Average Row-Level Ratios)

$$\text{Loss Ratio} = \frac{\sum \text{incurred\_claims\_inr}}{\sum \text{earned\_premium\_inr}}$$

Always aggregate the numerator and denominator **first**, then divide. Never compute `incurred_claims_inr / earned_premium_inr` per row and take `AVG(...)`—that gives small and large policies equal weight and produces the wrong loss ratio.

---

## Part 1 — Tableau Public (Web Authoring)

1. Go to [public.tableau.com](https://public.tableau.com), sign in, and click **Create → Web Authoring**.
2. In the **Connect to Data** dialog, select the **Files** tab, click **Upload from computer**, and choose `exports/policies_summary.csv`.
3. Click **Sheet 1** at the bottom-left to open the workspace.

### Step 1: Make `policy_year` a Dimension (Discrete)
- In the left **Data** pane, find `policy_year`.
- Click the small arrow (`▾`) next to `policy_year` → **Convert to Dimension** (and if needed, **Convert to Discrete**). This ensures charts show `2021, 2022, 2023, 2024` instead of `2,020.5`.

### Step 2: Create the Calculated Fields
Click the small arrow (`▾`) at the top-right of the **Data** pane → **Create Calculated Field…** and create these two fields:

1. **Name:** `Policy Count`
   ```tableau
   COUNTD([policy_id])
   ```
2. **Name:** `Loss Ratio`
   ```tableau
   SUM([incurred_claims_inr]) / SUM([earned_premium_inr])
   ```
- Right-click `Loss Ratio` in the Data pane → **Default Properties → Number Format… → Percentage** (1 or 2 decimal places).
- Optionally right-click `earned_premium_inr` and `incurred_claims_inr` → **Default Properties → Number Format… → Currency (Custom)** → Prefix `₹`.

### Step 3: Build the 4 KPI Card Sheets
Create 4 separate sheets (click the **New Worksheet** icon at the bottom bar):

1. Rename sheet to **`KPI - Policies`**: drag **`Policy Count`** to **Text** on the Marks card. Set fit to **Entire View**.
2. Rename sheet to **`KPI - Earned Premium`**: drag **`earned_premium_inr`** (`SUM`) to **Text**. Set fit to **Entire View**.
3. Rename sheet to **`KPI - Incurred Claims`**: drag **`incurred_claims_inr`** (`SUM`) to **Text**. Set fit to **Entire View**.
4. Rename sheet to **`KPI - Loss Ratio`**: drag **`Loss Ratio`** (`AGG`) to **Text**. Set fit to **Entire View**.

*(Optional styling: click **Text** → `...` to enlarge the font and add a short label below each number.)*

### Step 4: Loss Ratio by Policy Year (Line Chart)
1. New Worksheet → rename to **`Yearly Trend`**.
2. Drag **`policy_year`** to **Columns**.
3. Drag **`Loss Ratio`** to **Rows**.
4. On the **Marks** card, change the dropdown from `Automatic` to **`Line`**.
5. Drag **`Loss Ratio`** onto **Label** to show exact percentages on each point.
6. *(Optional breakeven line)* Click the **Analytics** tab (top-left) → drag **Reference Line** onto the table → set Value to **Constant = `1`** (`100%`), Label = `100% Breakeven`.

### Step 5: Industry × Region (Heatmap)
1. New Worksheet → rename to **`Segment Heatmap`**.
2. Drag **`region`** to **Columns**.
3. Drag **`industry`** to **Rows**.
4. On the **Marks** card, change the dropdown to **`Square`**.
5. Drag **`Loss Ratio`** to **Color** and also drag **`Loss Ratio`** to **Label**.
6. Click **Color → Edit Colors…**:
   - Palette: **Red-Green Diverging** (check **Reversed** so red = high loss ratio, green = low).
   - Click **Advanced** → check **Start**, enter **`0`**; check **Center**, enter **`1`** (`100%`). Click **OK**.

### Step 6: Loss Ratio by Broker (Bar Chart)
1. New Worksheet → rename to **`Broker Ranking`**.
2. Drag **`broker`** to **Rows**.
3. Drag **`Loss Ratio`** to **Columns**.
4. Click the **Sort Descending** icon in the toolbar so the worst broker (`Deccan Shield`) is at the top.
5. Drag **`Loss Ratio`** to **Label** and **`Color`** (using the same reversed Red-Green palette starting at `0`, centered at `1`).

### Step 7: Add Filters (`policy_year` and `product`)
1. On the **`Yearly Trend`** sheet, drag **`policy_year`** to the **Filters** shelf → select **All** → **OK**.
2. Drag **`product`** to the **Filters** shelf → select **All** → **OK**.
3. Right-click each pill on the **Filters** shelf → **Apply to Worksheets → All Using This Data Source**.

### Step 8: Assemble the Dashboard
1. Click the **New Dashboard** icon at the bottom bar → rename to **`Underwriting Loss Ratio Dashboard`**.
2. Under **Size**, choose `Automatic` (or `Desktop Browser 1000 x 800`).
3. Drag the sheets onto the canvas:
   - Top row: `KPI - Policies`, `KPI - Earned Premium`, `KPI - Incurred Claims`, `KPI - Loss Ratio` side-by-side.
   - Middle row: `Yearly Trend` (left) and `Segment Heatmap` (right).
   - Bottom row: `Broker Ranking`.
4. Select any sheet → click its small menu arrow (`▾`) → **Filters → `policy_year`**, then repeat for **`product`**. Position both filter cards at the top or right side.
5. Click **File → Publish As…** to save to your Tableau Public profile.

---

## Part 2 — Power BI Desktop

1. Open **Power BI Desktop** (Windows).
2. Click **Home → Get data → Text/CSV**, select `exports/policies_summary.csv`, and click **Load**.
3. *(Check data types)* In **Table view** (left sidebar), verify `policy_year` is a whole number and `earned_premium_inr` / `incurred_claims_inr` are decimal numbers. Select `policy_year` → **Column tools → Summarization → Don't summarize**.

### Step 1: Create the DAX Measures
Click **Home → New measure** and create these 4 measures one by one:

```dax
Total Policies =
COUNTROWS(policies_summary)
```

```dax
Total Earned Premium =
SUM(policies_summary[earned_premium_inr])
```

```dax
Total Incurred Claims =
SUM(policies_summary[incurred_claims_inr])
```

```dax
Loss Ratio =
DIVIDE(
    SUM(policies_summary[incurred_claims_inr]),
    SUM(policies_summary[earned_premium_inr]),
    0
)
```

*(Select the `Loss Ratio` measure → **Measure tools → Format** → choose **Percentage**, 2 decimal places. Optionally format the two currency measures with `₹` / INR.)*

### Step 2: Build the 4 KPI Cards
Switch to **Report view** (top-left icon). For each KPI:
1. Click the **Card** visual in the **Visualizations** pane.
2. Drag one measure into **Fields**:
   - Card 1: `Total Policies`
   - Card 2: `Total Earned Premium`
   - Card 3: `Total Incurred Claims`
   - Card 4: `Loss Ratio`
3. Arrange all 4 cards horizontally across the top of the canvas.

### Step 3: Loss Ratio by Policy Year (Line Chart)
1. Click empty canvas → choose **Line chart**.
2. Drag **`policy_year`** to **X-axis**.
3. Drag **`Loss Ratio`** to **Y-axis**.
4. In **Format visual → X-axis → Type**, select **Categorical** (prevents `2021.5` ticks).
5. Turn on **Format visual → Data labels**.
6. *(Optional breakeven line)* Click the **Analytics** magnifying-glass icon on the Visualizations pane → **Constant line → Add** → Value = **`1`** (`100%`).

### Step 4: Industry × Region (Heatmap via Matrix)
1. Click empty canvas → choose **Matrix**.
2. Drag **`industry`** to **Rows**.
3. Drag **`region`** to **Columns**.
4. Drag **`Loss Ratio`** to **Values**.
5. In **Format visual → Cell elements**:
   - Select **Loss Ratio** in the series dropdown.
   - Toggle **Background color** to **On**, then click **`fx`**.
   - Format style: **Gradient**.
   - Minimum: **Custom = `0`** (Green `#2E8B57`).
   - Check **Add a middle color**: **Custom = `1`** (Yellow `#F7E9A0`).
   - Maximum: **Highest value** (Red `#D9534F`).
   - Click **OK**.
6. Turn off **Row subtotals** and **Column subtotals** under **Format visual** for a cleaner grid.

### Step 5: Loss Ratio by Broker (Bar Chart)
1. Click empty canvas → choose **Clustered bar chart**.
2. Drag **`broker`** to **Y-axis**.
3. Drag **`Loss Ratio`** to **X-axis**.
4. Click the `...` menu on the chart → **Sort axis → Loss Ratio → Sort descending**.
5. Turn on **Format visual → Data labels**.

### Step 6: Add Filters (Slicers for Year and Product)
1. Click empty canvas → choose **Slicer** → drag **`policy_year`** into **Field** (set **Slicer settings → Style** to **Tile** or **Dropdown**).
2. Click empty canvas → choose **Slicer** → drag **`product`** into **Field** (set style to **Dropdown**).
3. Power BI slicers automatically cross-filter all visuals on the page.

### Step 7: Save
Click **File → Save** and save your `.pbix` file. *(Note: do not commit large `.pbix` extracts unless you intend to share them; screenshots or a published link work well in the repo.)*

---

## Expected Values for Verification (from `exports/policies_summary.csv`)

Use these exact numbers to confirm your formulas and visuals are correct (no double-counting, no row-level ratio averaging).

### Overall Totals (No Filters)
| Metric | Expected Value |
| :--- | ---: |
| Policies (`COUNTD(policy_id)` / `COUNTROWS`) | **9,852** |
| Incurred Claims Count (`SUM(incurred_claims_count)`) | **2,203** |
| Earned Premium (`SUM(earned_premium_inr)`) | **₹809,152,975.48** (`₹80.92 Cr`) |
| Incurred Claims (`SUM(incurred_claims_inr)`) | **₹621,438,783.50** (`₹62.14 Cr`) |
| Loss Ratio (`SUM(inc) / SUM(prem)`) | **76.80%** |

### By Policy Year (Line Chart)
| Policy Year | Policies | Earned Premium (₹) | Incurred Claims (₹) | Loss Ratio |
| :---: | ---: | ---: | ---: | ---: |
| 2021 | 2,195 | 176,864,137.72 | 80,326,696.85 | **45.42%** |
| 2022 | 2,364 | 200,323,201.44 | 130,450,661.07 | **65.12%** |
| 2023 | 2,589 | 209,183,396.18 | 164,578,554.01 | **78.68%** |
| 2024 | 2,704 | 222,782,240.14 | 246,082,871.57 | **110.46%** |

### Top 5 Worst Segments (Heatmap Check)
| Industry | Region | Policies | Loss Ratio |
| :--- | :--- | ---: | ---: |
| Construction | West | 447 | **258.04%** |
| Logistics & Transport | North | 370 | **174.52%** |
| Manufacturing | East | 259 | **159.98%** |
| Construction | Northeast | 82 | **115.45%** |
| Healthcare | Northeast | 53 | **95.47%** |

### Bottom 3 Segments (Heatmap Check)
| Industry | Region | Policies | Loss Ratio |
| :--- | :--- | ---: | ---: |
| IT & Services | East | 195 | **13.68%** |
| Healthcare | East | 165 | **19.19%** |
| Retail & Hospitality | Central | 152 | **21.40%** |

### By Broker (Bar Chart, Sorted Highest to Lowest)
| Broker | Policies | Loss Ratio |
| :--- | ---: | ---: |
| Deccan Shield | 1,260 | **84.74%** |
| Crest Insurance Brokers | 1,256 | **80.78%** |
| Echelon Cover | 1,191 | **78.94%** |
| Ganga Assurance Partners | 985 | **78.05%** |
| Horizon Risk India | 1,035 | **77.49%** |
| FirstLine Brokers | 1,202 | **75.50%** |
| Bharat Risk Advisors | 1,308 | **71.94%** |
| Apex Broking | 1,615 | **70.85%** |

### Filter Spot-Checks
- **`product = Workers Compensation` (all years):** 2,765 policies | Earned Premium `₹243,887,199.13` | Incurred Claims `₹216,483,599.21` | Loss Ratio **`88.76%`**
- **`policy_year = 2024` AND `product = Workers Compensation`:** 782 policies | Earned Premium `₹70,000,047.51` | Incurred Claims `₹90,244,466.85` | Loss Ratio **`128.92%`**

*(If your unfiltered `earned_premium_inr` is higher than ₹80.92 Cr, check that you didn't join `claims_clean.csv` directly without aggregating. If your Loss Ratio differs from 76.80%, check that you didn't average row-level ratios.)*

---

## Published Dashboards (Add Yours Here)
- **Tableau Public:** *(not yet added — paste your published link and screenshot here once built)*
- **Power BI:** *(not yet added — paste your screenshot or share link here once built)*
