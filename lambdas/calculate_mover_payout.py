"""
Lambda: calculate_mover_payout (Task 2)

Calculates mover payout for a completed job based on Movd's margin structure.

Default split: 70% to mover, 30% to Movd (configurable via MOVER_MARGIN_PERCENT env var).

Reads from movd_booked_jobs:
- estimated_total_cents: Original booking estimate
- final_amount_cents: Final charged amount (after adjustments)
- day_of_adjustments_cents: Day-of changes (added/removed items, services)

Creates payout record in movd_payouts with:
- PK: PAYOUT#{booking_id}
- Status: PENDING (→ PAID when payment confirmed)
- Due date: 5 business days from creation
"""
import os
import json
import boto3
from datetime import datetime, timedelta
from decimal import Decimal

dynamodb = boto3.resource("dynamodb")
payouts_table = dynamodb.Table(os.environ["PAYOUTS_TABLE"])
booked_jobs_table = dynamodb.Table(os.environ["BOOKED_JOBS_TABLE"])


def add_business_days(start_date: datetime, days: int) -> datetime:
    """Add business days (skip weekends) to a date."""
    current = start_date
    added = 0
    while added < days:
        current += timedelta(days=1)
        if current.weekday() < 5:  # Monday=0 through Friday=4
            added += 1
    return current


def calculate_payout(booking: dict) -> dict:
    """
    Calculate mover payout from booking financials.
    
    Logic:
    1. Take final_amount_cents (or estimated_total_cents if final not set)
    2. Subtract Movd's margin (default 30%)
    3. Apply any day-of adjustments (100% to mover for additional work)
    4. Return payout breakdown
    """
    margin_percent = int(os.environ.get("MOVER_MARGIN_PERCENT", "30"))
    mover_percent = 100 - margin_percent
    
    # Get financial amounts (all in cents)
    estimated_total = int(booking.get("estimated_total_cents", 0) or 0)
    final_amount = int(booking.get("final_amount_cents", 0) or 0)
    day_of_adjustments = int(booking.get("day_of_adjustments_cents", 0) or 0)
    
    # Use final amount if available, otherwise estimated
    base_amount = final_amount if final_amount > 0 else estimated_total
    
    # Calculate base payout (mover's share of the base amount)
    base_payout = int(base_amount * mover_percent / 100)
    
    # Day-of adjustments: mover gets their percentage of adjustments too
    adjustment_payout = int(day_of_adjustments * mover_percent / 100)
    
    total_payout = base_payout + adjustment_payout
    
    return {
        "base_amount_cents": base_amount,
        "base_payout_cents": base_payout,
        "adjustment_cents": day_of_adjustments,
        "adjustment_payout_cents": adjustment_payout,
        "total_payout_cents": total_payout,
        "margin_percent": margin_percent,
        "mover_percent": mover_percent,
    }


def handler(event, context):
    """
    Handler — can be triggered by:
    1. DynamoDB stream event (when booking is updated with final amounts)
    2. Direct invocation with {"booking_id": "..."} payload
    
    Creates/updates a payout record in movd_payouts.
    """
    # Support direct invocation
    if "booking_id" in event:
        booking_id = event["booking_id"]
        # Fetch booking from DynamoDB
        response = booked_jobs_table.get_item(Key={"pk": f"BOOKING#{booking_id}"})
        booking = response.get("Item", {})
        if not booking:
            return {"statusCode": 404, "body": json.dumps({"error": f"Booking {booking_id} not found"})}
        
        process_booking_payout(booking_id, booking)
        return {"statusCode": 200, "body": json.dumps({"booking_id": booking_id, "status": "processed"})}
    
    # DynamoDB stream processing
    records = event.get("Records", [])
    for record in records:
        if record.get("eventName") not in ("INSERT", "MODIFY"):
            continue
        
        new_image = record.get("dynamodb", {}).get("NewImage", {})
        booking = {k: list(v.values())[0] for k, v in new_image.items()}
        booking_id = booking.get("bookingID") or booking.get("id", "unknown")
        
        process_booking_payout(booking_id, booking)
    
    return {"statusCode": 200}


def process_booking_payout(booking_id: str, booking: dict) -> None:
    """Create or update a payout record for the given booking."""
    payout = calculate_payout(booking)
    mover_name = booking.get("moverName") or booking.get("assignedMoverName", "Unknown Mover")
    
    now = datetime.utcnow()
    due_date = add_business_days(now, 5)
    
    payouts_table.put_item(Item={
        "pk": f"PAYOUT#{booking_id}",
        "booking_id": booking_id,
        "mover_name": mover_name,
        "base_payout_cents": payout["base_payout_cents"],
        "adjustment_payout_cents": payout["adjustment_payout_cents"],
        "total_payout_cents": payout["total_payout_cents"],
        "base_amount_cents": payout["base_amount_cents"],
        "margin_percent": payout["margin_percent"],
        "status": "PENDING",  # PENDING → PAID
        "due_date": due_date.strftime("%Y-%m-%d"),
        "created_at": now.isoformat(),
        "paid_at": "",
        "notes": "",
    })
    
    print(f"[PAYOUT] Created for booking {booking_id}: ${payout['total_payout_cents']/100:.2f} to {mover_name}, due {due_date.strftime('%Y-%m-%d')}")
