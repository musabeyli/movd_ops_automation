"""
Lambda: check_pending_payouts (Task 2 - daily reminder)

Runs daily at 9 AM EST via EventBridge.
Queries movd_payouts for PENDING payouts past their due date.
Sends reminder emails via SES to Matt/admin.

This ensures no mover payout falls through the cracks.
"""
import os
import json
import boto3
from datetime import datetime

dynamodb = boto3.resource("dynamodb")
ses = boto3.client("ses")
payouts_table = dynamodb.Table(os.environ["PAYOUTS_TABLE"])
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "moves@movd.nyc")


def handler(event, context):
    """
    Scan for PENDING payouts where due_date <= today.
    Send a summary email to admin with all overdue payouts.
    """
    today = datetime.utcnow().strftime("%Y-%m-%d")
    
    # Query GSI for pending payouts
    response = payouts_table.query(
        IndexName="status-due_date-index",
        KeyConditionExpression="status = :s AND due_date <= :today",
        ExpressionAttributeValues={
            ":s": "PENDING",
            ":today": today,
        },
    )
    
    overdue_payouts = response.get("Items", [])
    
    if not overdue_payouts:
        print("[PAYOUTS] No overdue payouts found.")
        return {"statusCode": 200, "body": json.dumps({"overdue": 0})}
    
    print(f"[PAYOUTS] Found {len(overdue_payouts)} overdue payouts")
    
    # Build summary email
    lines = [f"⚠️ {len(overdue_payouts)} Overdue Mover Payout(s)\n"]
    total_overdue_cents = 0
    
    for p in overdue_payouts:
        total_cents = int(p.get("total_payout_cents", 0))
        total_overdue_cents += total_cents
        lines.append(
            f"• Booking {p.get('booking_id', '?')}: "
            f"${total_cents/100:.2f} to {p.get('mover_name', '?')} "
            f"(due {p.get('due_date', '?')})"
        )
    
    lines.append(f"\nTotal overdue: ${total_overdue_cents/100:.2f}")
    lines.append("\nPlease process these payouts in the admin dashboard.")
    
    body = "\n".join(lines)
    
    # Send email via SES
    try:
        ses.send_email(
            Source=SENDER_EMAIL,
            Destination={"ToAddresses": [SENDER_EMAIL]},  # Send to admin/Matt
            Message={
                "Subject": {"Data": f"⚠️ {len(overdue_payouts)} Overdue Mover Payouts — Action Required"},
                "Body": {"Text": {"Data": body}},
            },
        )
        print(f"[PAYOUTS] Reminder email sent for {len(overdue_payouts)} payouts")
    except Exception as e:
        print(f"[PAYOUTS] Failed to send email: {e}")
    
    return {
        "statusCode": 200,
        "body": json.dumps({"overdue": len(overdue_payouts), "total_cents": total_overdue_cents}),
    }
