import json
import logging
import requests
from django.conf import settings
from django.db import transaction
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------
# Paystack Utility Helper with Detailed Prints
# ------------------------------------------------------------------
def create_paystack_recipient(account_name, account_number, bank_code, payout_type="mobile_money", currency="KES"):
    """
    Creates a Transfer Recipient on Paystack with full request & response logging.
    """
    url = "https://api.paystack.co/transferrecipient"
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', '')
    
    headers = {
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "type": payout_type,
        "name": account_name,
        "account_number": account_number,
        "bank_code": bank_code,
        "currency": currency,
    }

    print("\n==================== [PAYSTACK RECIPIENT REQUEST] ====================")
    print(f"Target URL: {url}")
    print(f"Secret Key Configured: {'YES' if secret_key else 'NO (MISSING SECRET KEY!)'}")
    print(f"Payload: {json.dumps(payload, indent=2)}")
    print("======================================================================\n")

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        res_data = response.json()

        print("==================== [PAYSTACK RECIPIENT RESPONSE] ====================")
        print(f"HTTP Status Code: {response.status_code}")
        print(f"Response Body: {json.dumps(res_data, indent=2)}")
        print("=======================================================================\n")

        if response.status_code in [200, 201] and res_data.get("status"):
            recipient_code = res_data["data"]["recipient_code"]
            print(f"SUCCESS: Generated Paystack Recipient Code -> {recipient_code}")
            return recipient_code
        else:
            error_msg = res_data.get("message", "Failed to create Paystack recipient.")
            print(f"PAYSTACK ERROR: {error_msg}")
            raise ValueError(error_msg)

    except requests.RequestException as e:
        print(f"NETWORK ERROR connecting to Paystack: {str(e)}")
        logger.error(f"Paystack recipient API error: {str(e)}")
        raise ValueError("Could not connect to payment gateway to register payout method.")






import json
import logging
import requests
from django.conf import settings

logger = logging.getLogger(__name__)

def initiate_paystack_transfer(recipient_code, amount_in_kes, transfer_reference, reason="Provider Earnings Withdrawal"):
    """
    Initiates a payout transfer from your Paystack main balance to a Provider's recipient_code.
    """
    url = "https://api.paystack.co/transfer"
    secret_key = getattr(settings, 'PAYSTACK_SECRET_KEY', '')
    
    headers = {
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }
    
    # Paystack expects integer minor units (KES 100.00 = 10000)
    amount_in_cents = int(round(float(amount_in_kes) * 100))

    payload = {
        "source": "balance",
        "amount": amount_in_cents,
        "recipient": recipient_code,
        "reason": reason,
        "reference": transfer_reference,
        "currency": "KES",
    }

    print("\n==================== [PAYSTACK TRANSFER REQUEST] ====================")
    print(f"Transfer Reference: {transfer_reference}")
    print(f"Amount (KES): {amount_in_kes} | Minor Units: {amount_in_cents}")
    print(f"Recipient Code: {recipient_code}")
    print("=====================================================================\n")

    try:
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        res_data = response.json()

        print("==================== [PAYSTACK TRANSFER RESPONSE] ====================")
        print(f"HTTP Status: {response.status_code}")
        print(f"Response Body: {json.dumps(res_data, indent=2)}")
        print("======================================================================\n")

        if response.status_code in [200, 201] and res_data.get("status"):
            transfer_data = res_data.get("data", {})
            return {
                "success": True,
                "transfer_code": transfer_data.get("transfer_code"),
                "status": transfer_data.get("status"), # e.g. 'success', 'pending'
                "reference": transfer_data.get("reference"),
            }
        else:
            error_msg = res_data.get("message", "Paystack transfer request failed.")
            logger.error(f"[Paystack Transfer Error] {error_msg}")
            return {"success": False, "error": error_msg}

    except requests.RequestException as e:
        logger.error(f"[Paystack Network Error] {str(e)}")
        return {"success": False, "error": "Could not reach payment gateway for withdrawal."}