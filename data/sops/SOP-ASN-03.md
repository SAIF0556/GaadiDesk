---
sop_id: SOP-ASN-03
title: "Why assignment is blocked (maintenance, KYC pending, expired documents)"
module: assignment
version: 1
owner_pod: pod-allocation
status: illustrative
---
# Why assignment is blocked (maintenance, KYC pending, expired documents)

> Illustrative placeholder SOP written for the demo. Replace with the fleet company's real procedure.

## 1. Common reasons

Assignment is blocked for one of these reasons:
- The vehicle is under maintenance (error ASN-423).
- The driver's KYC is pending or failed.
- A vehicle document (RC, insurance, fitness, permit) has expired.
- The vehicle or driver already has an active assignment (error ASN-409).

## 2. Vehicle under maintenance (ASN-423)

ASN-423 "Vehicle under maintenance" is expected while the vehicle has an open work order. It is not a bug.
1. Open the vehicle card and go to the Maintenance tab.
2. Find the open work order (for example WO-311).
3. Ask the garage or ops to complete and close the work order.
4. After it is closed the vehicle status returns to Active and you can assign a driver.

## 3. KYC pending or documents expired

The driver partner's KYC status must be Verified. Open the driver profile and check the KYC tab.
Check the vehicle's Documents tab for any document marked Expired. Renew it using SOP-DOC-01, then try assigning again.

## Quick answer (Hinglish)

ASN-423 ka matlab gaadi maintenance mein hai. Jab tak open work order close nahi hota, assign nahi hoga, ye bug nahi hai. KYC pending ho ya document expire ho gaya ho to pehle wo theek karo.
