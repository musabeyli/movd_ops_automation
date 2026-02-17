"""
Lambda: review_followup (Task 6)

Runs daily via EventBridge at 9 AM EST.
Manages review collection with gift card incentive:

Timeline:
- 3 days post-move: Email with internal review form + Google Business link
- 7 days post-move: SMS reminder if no review yet
- 14 days post-move: Final reminder email
- On completion: Trigger $15 Amazon e-gift card (placeholder)

Tracks in movd_reviews:
- internal_review_completed: bool
- google_review_completed: bool
- gift_card_sent: bool
"""
import os
import json
import boto3
from datetime import datetime, timedelta

dynamodb = boto3.resource("dynamodb")
ses = boto3.client("ses")
sns = boto3.client("sns")
reviews_table = dynamodb.Table(os.environ["REVIEWS_TABLE"])

SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "moves@movd.nyc")
GOOGLE_REVIEW_URL = os.environ.get("GOOGLE_REVIEW_URL", "https://g.page/r/movd-nyc/review")
INTERNAL_REVIEW_URL = os.environ.get("INTERNAL_REVIEW_URL", "https://movd.nyc/review")


def send_email(to: str, subject: str, body_html: str, body_text: str) -> bool:
    if not to:
        return False
    try:
        ses.send_email(
            Source=SENDER_EMAIL,
            Destination={"ToAddresses": [to]},
            Message={
                "Subject": {"Data": subject},
                "Body": {
                    "Text": {"Data": body_text},
                    "Html": {"Data": body_html},
                },
            },
        )
        return True
    except Exception as e:
        print(f"[EMAIL] Failed: {e}")
        return False


def send_sms(phone: str, message: str) -> bool:
    if not phone:
        return False
    clean = phone.replace("-", "").replace("(", "").replace(")", "").replace(" ", "")
    if not clean.startswith("+"):
        clean = f"+1{clean}"
    try:
        sns.publish(PhoneNumber=clean, Message=message)
        return True
    except Exception as e:
        print(f"[SMS] Failed: {e}")
        return False


def send_gift_card(review_record: dict) -> None:
    """
    PLACEHOLDER: Send $15 Amazon e-gift card.
    
    ⚠️ Needs Matt's Amazon Incentives API credentials to implement.
    See: https://developer.amazon.com/docs/incentives-api/incentives-api.html
    
    When implemented:
    1. Call Amazon Incentives API to create $15 gift card
    2. Store gift card code in review record
    3. Email gift card code to customer
    """
    booking_id = review_record.get("booking_id", "unknown")
    customer_email = review_record.get("customer_email", "")
    
    print(f"[GIFT_CARD] PLACEHOLDER: Would send $15 Amazon gift card to {customer_email} for booking {booking_id}")
    
    # TODO: Implement when Amazon Incentives API credentials are available
    # gift_card_code = amazon_incentives.create_gift_card(amount=15.00, currency="USD")
    # send_email(customer_email, "Your $15 Amazon Gift Card from Movd! 🎁", ...)
    # update review record with gift_card_code and gift_card_sent=True


def handler(event, context):
    """
    Query reviews table for records where next_followup_date = today.
    Send appropriate follow-up based on where we are in the timeline.
    """
    today = datetime.utcnow().strftime("%Y-%m-%d")
    today_date = datetime.utcnow().date()
    
    # Query GSI for follow-ups due today
    response = reviews_table.query(
        IndexName="next_followup_date-index",
        KeyConditionExpression="next_followup_date = :today",
        ExpressionAttributeValues={":today": today},
    )
    
    records = response.get("Items", [])
    followups_sent = 0
    
    for record in records:
        booking_id = record.get("booking_id", "")
        customer_name = record.get("customer_name", "there")
        customer_email = record.get("customer_email", "")
        customer_phone = record.get("customer_phone", "")
        move_date_str = record.get("move_date", "")
        
        # Skip if both reviews already completed
        if record.get("internal_review_completed") and record.get("google_review_completed"):
            if not record.get("gift_card_sent"):
                send_gift_card(record)
            continue
        
        try:
            move_date = datetime.strptime(move_date_str, "%Y-%m-%d").date()
        except (ValueError, TypeError):
            continue
        
        days_since_move = (today_date - move_date).days
        update_expr_parts = []
        expr_values = {}
        
        # 3-day follow-up: Initial review request email
        if days_since_move >= 3 and not record.get("followup_3day_sent"):
            review_url = f"{INTERNAL_REVIEW_URL}/{booking_id}"
            
            html = f"""
            <div style="font-family:sans-serif;max-width:600px;margin:0 auto">
                <h2>Hi {customer_name}! How was your move? 🏠</h2>
                <p>We hope you're settling into your new place! We'd love to hear about your experience.</p>
                
                <h3>Get a $15 Amazon Gift Card! 🎁</h3>
                <p>Complete <strong>both</strong> reviews to receive your gift card:</p>
                
                <ol>
                    <li><a href="{review_url}" style="color:#2563eb;font-weight:bold">Leave a review on Movd</a></li>
                    <li><a href="{GOOGLE_REVIEW_URL}" style="color:#2563eb;font-weight:bold">Leave a review on Google</a></li>
                </ol>
                
                <p>Once both are completed, we'll email your $15 Amazon e-gift card within 24 hours!</p>
                
                <p>Thank you for choosing Movd! 🚚</p>
                <p>— The Movd Team</p>
            </div>
            """
            
            text = (
                f"Hi {customer_name}! How was your move?\n\n"
                f"Get a $15 Amazon Gift Card by leaving reviews:\n"
                f"1. Movd review: {review_url}\n"
                f"2. Google review: {GOOGLE_REVIEW_URL}\n\n"
                f"Complete both to get your gift card!\n— The Movd Team"
            )
            
            send_email(customer_email, "Get a $15 Amazon Gift Card — Tell us about your move! ⭐", html, text)
            update_expr_parts.append("followup_3day_sent = :true")
            expr_values[":true"] = True
            followups_sent += 1
        
        # 7-day follow-up: SMS reminder
        elif days_since_move >= 7 and not record.get("followup_7day_sent"):
            send_sms(
                customer_phone,
                f"Hi {customer_name}! Don't forget your $15 Amazon gift card. "
                f"Review us on Google: {GOOGLE_REVIEW_URL} — Movd"
            )
            update_expr_parts.append("followup_7day_sent = :true")
            expr_values[":true"] = True
            followups_sent += 1
        
        # 14-day follow-up: Final reminder email
        elif days_since_move >= 14 and not record.get("followup_14day_sent"):
            html = f"""
            <div style="font-family:sans-serif;max-width:600px;margin:0 auto">
                <h2>Last chance for your $15 gift card, {customer_name}! 🎁</h2>
                <p>This is a friendly final reminder — your $15 Amazon e-gift card is waiting for you!</p>
                <p><a href="{GOOGLE_REVIEW_URL}" style="color:#2563eb;font-weight:bold">Review us on Google →</a></p>
                <p><a href="{INTERNAL_REVIEW_URL}/{booking_id}" style="color:#2563eb;font-weight:bold">Review on Movd →</a></p>
                <p>— The Movd Team 🚚</p>
            </div>
            """
            text = (
                f"Last chance, {customer_name}! Get your $15 Amazon gift card.\n"
                f"Google: {GOOGLE_REVIEW_URL}\n"
                f"Movd: {INTERNAL_REVIEW_URL}/{booking_id}\n— The Movd Team"
            )
            send_email(customer_email, "Last chance for your $15 Amazon gift card! 🎁", html, text)
            update_expr_parts.append("followup_14day_sent = :true")
            expr_values[":true"] = True
            followups_sent += 1
        
        # Calculate next follow-up date
        if days_since_move < 7:
            next_date = (move_date + timedelta(days=7)).isoformat()
        elif days_since_move < 14:
            next_date = (move_date + timedelta(days=14)).isoformat()
        else:
            next_date = ""  # No more follow-ups
        
        update_expr_parts.append("next_followup_date = :nfd")
        expr_values[":nfd"] = next_date
        
        if update_expr_parts:
            reviews_table.update_item(
                Key={"pk": record["pk"]},
                UpdateExpression="SET " + ", ".join(update_expr_parts),
                ExpressionAttributeValues=expr_values,
            )
    
    print(f"[REVIEW_FOLLOWUP] Processed {len(records)} records, sent {followups_sent} follow-ups")
    return {"statusCode": 200, "body": json.dumps({"records": len(records), "followups_sent": followups_sent})}
