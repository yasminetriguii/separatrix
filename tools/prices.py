"""Print current retail prices for the meters this project uses.

Queries the public Azure Retail Prices API; no subscription access is needed.
"""

import json
import sys
import urllib.parse
import urllib.request

REGION = sys.argv[1] if len(sys.argv) > 1 else "northcentralus"
SERVICES = {
    "Azure Container Apps": ("Standard vCPU Active Usage", "Standard Memory Active Usage",
                             "Standard Requests"),
    "Functions": ("On Demand Execution Time", "On Demand Total Executions"),
    "Log Analytics": ("Analytics Logs Data Ingestion", "Pay-as-you-go Data Ingestion"),
    "Storage": ("Hot LRS Data Stored", "LRS Write Operations"),
    "Container Registry": ("Basic Registry Unit",),
}

for service, meters in SERVICES.items():
    query = (f"serviceName eq '{service}' and armRegionName eq '{REGION}' "
             "and priceType eq 'Consumption'")
    url = "https://prices.azure.com/api/retail/prices?$filter=" + urllib.parse.quote(query)
    seen = set()
    while url:
        with urllib.request.urlopen(url, timeout=60) as response:
            page = json.load(response)
        for item in page["Items"]:
            key = (item["productName"], item["meterName"], item["retailPrice"])
            relevant = item["meterName"] in meters
            if service == "Storage":
                relevant = relevant and item["productName"] == "General Block Blob v2"
            if relevant and key not in seen:
                seen.add(key)
                print(f"{service:21} {item['meterName']:32} "
                      f"{item['retailPrice']:<10} USD / {item['unitOfMeasure']}")
        url = page.get("NextPageLink")
