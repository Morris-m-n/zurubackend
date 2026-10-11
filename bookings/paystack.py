import requests
from django.conf import settings
from rest_framework.exceptions import APIException


class PaystackPaymentService:
    PAYSTACK_INITIALIZE_URL = "https://api.paystack.co/transaction/initialize"

    @classmethod
    def initialize_booking_payment(cls, booking, user_email):
        """
        Initializes direct Paystack checkout collection to Zuru platform account.
        Payouts to providers will be processed separately via the Paystack Transfers API.
        """
        headers = {
            "Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}",
            "Content-Type": "application/json"
        }

        # Convert total KES amount to subunits (cents)
        amount_in_cents = int(booking.total_amount * 100)

        payload = {
            "email": user_email,
            "amount": amount_in_cents,
            "currency": "KES",
            "reference": booking.reference_code,
            "callback_url": "zuru://checkout/success", # Deep-link callback for Android App
            "metadata": {
                "booking_id": str(booking.id),
                "customer_id": str(booking.customer.id),
                "legs_count": booking.legs.count(),
                "platform_commission": str(booking.platform_commission),
                "provider_payout_total": str(booking.provider_payout_total)
            }
        }

        try:
            response = requests.post(
                cls.PAYSTACK_INITIALIZE_URL, 
                json=payload, 
                headers=headers, 
                timeout=10
            )
            res_data = response.json()

            if response.status_code == 200 and res_data.get("status"):
                return {
                    "authorization_url": res_data['data']['authorization_url'],
                    "access_code": res_data['data']['access_code'],
                    "reference": res_data['data']['reference']
                }
            else:
                raise APIException(
                    f"Paystack Error: {res_data.get('message', 'Initialization failed')}"
                )
        except requests.RequestException as e:
            raise APIException(f"Payment gateway connection failed: {str(e)}")