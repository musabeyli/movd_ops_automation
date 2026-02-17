"""
Lambda: process_booking
Triggered when a new booking is confirmed in movd_booked_jobs (via DynamoDB Stream).

Does three things:
1. TASK 1: Creates a box delivery record based on booking tier
2. TASK 5: Creates a personalized client task timeline
3. TASK 6: Creates a review tracking record

PK format for each table:
- movd_box_deliveries: BOOKING#{booking_id}
- movd_client_tasks: CLIENT#{booking_id}
- movd_reviews: REVIEW#{booking_id}
"""
import os
import json
import boto3
from datetime import datetime, timedelta
from decimal import Decimal

dynamodb = boto3.resource("dynamodb")
box_table = dynamodb.Table(os.environ["BOX_DELIVERIES_TABLE"])
tasks_table = dynamodb.Table(os.environ["CLIENT_TASKS_TABLE"])
reviews_table = dynamodb.Table(os.environ["REVIEWS_TABLE"])


# ─── TASK 1: Box Kit Definitions ───────────────────────────
# Each tier maps to a specific box kit with items and estimated cost.
# Matt can adjust quantities/items as needed.

BOX_KITS = {
    "Economy": {
        "items": [
            {"name": "Medium boxes", "quantity": 10},
            {"name": "Large boxes", "quantity": 5},
            {"name": "Packing tape (rolls)", "quantity": 2},
            {"name": "Bubble wrap (roll)", "quantity": 1},
        ],
        "estimated_cost_cents": 4500,  # ~$45
    },
    "Preferred": {
        "items": [
            {"name": "Medium boxes", "quantity": 15},
            {"name": "Large boxes", "quantity": 10},
            {"name": "Wardrobe boxes", "quantity": 2},
            {"name": "Packing tape (rolls)", "quantity": 3},
            {"name": "Bubble wrap (roll)", "quantity": 2},
            {"name": "Markers (pack)", "quantity": 1},
        ],
        "estimated_cost_cents": 7500,  # ~$75
    },
    "Premium": {
        "items": [
            {"name": "Medium boxes", "quantity": 20},
            {"name": "Large boxes", "quantity": 15},
            {"name": "Wardrobe boxes", "quantity": 4},
            {"name": "Dish pack kit", "quantity": 1},
            {"name": "Packing tape (rolls)", "quantity": 4},
            {"name": "Bubble wrap (rolls)", "quantity": 3},
            {"name": "Markers (pack)", "quantity": 1},
            {"name": "Mattress bag (queen)", "quantity": 1},
        ],
        "estimated_cost_cents": 12000,  # ~$120
    },
}


def create_box_delivery(booking: dict) -> None:
    """
    TASK 1: Create box delivery tracking record.
    
    Determines the box kit based on tier, creates a record in movd_box_deliveries.
    Amazon ordering is a placeholder — needs Matt's Amazon Business credentials.
    """
    booking_id = booking.get("bookingID") or booking.get("id", "unknown")
    tier = booking.get("tier", "Economy")
    kit = BOX_KITS.get(tier, BOX_KITS["Economy"])
    
    # Extract delivery address (pickup address for box delivery)
    pickup = booking.get("pickupLocation", {})
    delivery_address = pickup.get("street", "") or pickup.get("address", "")
    apartment = pickup.get("apartment", "") or pickup.get("unit", "")
    
    now = datetime.utcnow().isoformat()
    
    box_table.put_item(Item={
        "pk": f"BOOKING#{booking_id}",
        "booking_id": booking_id,
        "tier": tier,
        "kit_items": kit["items"],
        "estimated_cost_cents": kit["estimated_cost_cents"],
        "delivery_address": delivery_address,
        "apartment_number": apartment,
        "amazon_order_id": "",  # PLACEHOLDER: Set when Amazon API integration is ready
        "status": "PENDING_ORDER",  # PENDING_ORDER → ORDERED → SHIPPED → DELIVERED
        "ordered_at": "",
        "delivered_at": "",
        "created_at": now,
        "notes": "Auto-created on booking confirmation. Amazon ordering needs API credentials from Matt.",
    })
    
    # ⚠️ PLACEHOLDER: Amazon ordering webhook
    # When Matt provides Amazon Business API credentials, implement:
    # 1. Build cart with kit items
    # 2. Set delivery address (including apartment number!)
    # 3. Place order
    # 4. Store amazon_order_id
    # 5. Update status to ORDERED
    print(f"[BOX_DELIVERY] Created for booking {booking_id}, tier={tier}, address={delivery_address} apt={apartment}")


def create_client_tasks(booking: dict) -> None:
    """
    TASK 5: Create personalized client task timeline.
    
    Generates a list of tasks from Day 0 (booking) through Move Day +7,
    with specific messages for email and SMS at each milestone.
    """
    booking_id = booking.get("bookingID") or booking.get("id", "unknown")
    customer_name = booking.get("contactName") or booking.get("customerName", "there")
    customer_email = booking.get("contactEmail") or booking.get("customerEmail", "")
    customer_phone = booking.get("contactPhoneNumber") or booking.get("customerPhone", "")
    move_date_str = booking.get("date") or booking.get("moveDate", "")
    
    # Parse move date
    try:
        move_date = datetime.strptime(move_date_str[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        move_date = datetime.utcnow() + timedelta(days=14)  # fallback
    
    # Determine home size from booking data for personalized checklist
    home_size = booking.get("homeSize", "apartment")
    arrival_time = booking.get("preferredArrivalTime", "AM")
    
    now = datetime.utcnow()
    
    # Build task timeline
    # "relative_days" = days from booking (positive) or days before move (negative)
    tasks = [
        {
            "id": "welcome",
            "send_date": now.strftime("%Y-%m-%d"),
            "channels": ["email", "sms"],
            "subject": "Welcome to Movd! Your move is booked 🎉",
            "message": f"Hi {customer_name}! Your move is booked for {move_date.strftime('%B %d, %Y')}. We'll guide you every step of the way.",
            "sent": False,
        },
        {
            "id": "packing_start",
            "send_date": (now + timedelta(days=1)).strftime("%Y-%m-%d"),
            "channels": ["email"],
            "subject": "Time to start packing!",
            "message": f"Hi {customer_name}, here's your personalized packing checklist based on your {home_size}. Start with items you use least!",
            "sent": False,
        },
        {
            "id": "inventory_update",
            "send_date": (now + timedelta(days=3)).strftime("%Y-%m-%d"),
            "channels": ["sms"],
            "subject": "Update your inventory",
            "message": f"Hi {customer_name}! Update your moving inventory if needed: https://movd.nyc/move/inventory",
            "sent": False,
        },
        {
            "id": "one_week_out",
            "send_date": (move_date - timedelta(days=7)).strftime("%Y-%m-%d"),
            "channels": ["email"],
            "subject": "One week until your move! 📦",
            "message": f"Hi {customer_name}, your move is one week away! Here's what to focus on this week: finish packing non-essentials, confirm building access, and label your boxes.",
            "sent": False,
        },
        {
            "id": "confirmation_call",
            "send_date": (move_date - timedelta(days=5)).strftime("%Y-%m-%d"),
            "channels": ["sms"],
            "subject": "Confirmation call scheduled",
            "message": f"Hi {customer_name}, we'll be calling to confirm details for your move on {move_date.strftime('%B %d')}. Please have your inventory finalized!",
            "sent": False,
            "trigger_matt": True,  # Flag: notify Matt to make the confirmation call
        },
        {
            "id": "building_access",
            "send_date": (move_date - timedelta(days=3)).strftime("%Y-%m-%d"),
            "channels": ["email", "sms"],
            "subject": "Building access reminder 🏢",
            "message": f"Hi {customer_name}, please notify your super/doorman about your move on {move_date.strftime('%B %d')}. Reserve the elevator if needed!",
            "sent": False,
        },
        {
            "id": "final_checklist",
            "send_date": (move_date - timedelta(days=2)).strftime("%Y-%m-%d"),
            "channels": ["email"],
            "subject": "Final checklist — 2 days to go!",
            "message": f"Hi {customer_name}, almost there! ✅ Boxes packed? ✅ Fragiles labeled? ✅ Essentials bag ready? ✅ Valuables secured?",
            "sent": False,
        },
        {
            "id": "eve_of_move",
            "send_date": (move_date - timedelta(days=1)).strftime("%Y-%m-%d"),
            "channels": ["sms"],
            "subject": "Tomorrow's the big day!",
            "message": f"Hi {customer_name}, tomorrow's the day! Your crew arrives in the {arrival_time}. Get a good night's sleep — we've got this! 💪",
            "sent": False,
        },
        {
            "id": "move_day",
            "send_date": move_date.strftime("%Y-%m-%d"),
            "channels": ["sms"],
            "subject": "Your crew is on the way!",
            "message": f"Good morning {customer_name}! Your Movd crew is on their way. We'll text you when they arrive. 🚚",
            "sent": False,
        },
        {
            "id": "feedback",
            "send_date": (move_date + timedelta(days=1)).strftime("%Y-%m-%d"),
            "channels": ["sms"],
            "subject": "How'd it go?",
            "message": f"Hi {customer_name}, hope you're settling in! Quick feedback on your move? https://movd.nyc/feedback/{booking_id}",
            "sent": False,
        },
        {
            "id": "review_request",
            "send_date": (move_date + timedelta(days=3)).strftime("%Y-%m-%d"),
            "channels": ["email"],
            "subject": "Get a $15 Amazon gift card — leave us a review! ⭐",
            "message": f"Hi {customer_name}, we'd love your feedback! Leave a review on Google and our site to receive a $15 Amazon e-gift card.",
            "sent": False,
        },
        {
            "id": "review_reminder",
            "send_date": (move_date + timedelta(days=7)).strftime("%Y-%m-%d"),
            "channels": ["sms"],
            "subject": "Last chance for your $15 gift card!",
            "message": f"Hi {customer_name}, don't forget your $15 Amazon gift card! Review us on Google: https://g.page/r/movd-nyc/review",
            "sent": False,
        },
    ]
    
    # Find next unsent task date for GSI
    next_task = next((t for t in tasks if not t["sent"]), None)
    next_task_date = next_task["send_date"] if next_task else ""
    
    tasks_table.put_item(Item={
        "pk": f"CLIENT#{booking_id}",
        "booking_id": booking_id,
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "move_date": move_date.strftime("%Y-%m-%d"),
        "home_size": home_size,
        "tasks": tasks,
        "next_task_date": next_task_date,
        "created_at": datetime.utcnow().isoformat(),
    })
    
    print(f"[CLIENT_TASKS] Created {len(tasks)} tasks for booking {booking_id}")


def create_review_record(booking: dict) -> None:
    """
    TASK 6: Create review tracking record.
    
    Sets up follow-up dates at 3, 7, and 14 days post-move.
    Tracks internal review + Google review completion.
    Gift card sent when both are completed.
    """
    booking_id = booking.get("bookingID") or booking.get("id", "unknown")
    customer_name = booking.get("contactName") or booking.get("customerName", "")
    customer_email = booking.get("contactEmail") or booking.get("customerEmail", "")
    customer_phone = booking.get("contactPhoneNumber") or booking.get("customerPhone", "")
    move_date_str = booking.get("date") or booking.get("moveDate", "")
    
    try:
        move_date = datetime.strptime(move_date_str[:10], "%Y-%m-%d")
    except (ValueError, TypeError):
        move_date = datetime.utcnow() + timedelta(days=14)
    
    reviews_table.put_item(Item={
        "pk": f"REVIEW#{booking_id}",
        "booking_id": booking_id,
        "customer_name": customer_name,
        "customer_email": customer_email,
        "customer_phone": customer_phone,
        "move_date": move_date.strftime("%Y-%m-%d"),
        "internal_review_completed": False,
        "google_review_completed": False,
        "gift_card_sent": False,
        "gift_card_code": "",  # PLACEHOLDER: Populated when Amazon Gift Card API is integrated
        "followup_3day_sent": False,
        "followup_7day_sent": False,
        "followup_14day_sent": False,
        "next_followup_date": (move_date + timedelta(days=3)).strftime("%Y-%m-%d"),
        "created_at": datetime.utcnow().isoformat(),
    })
    
    print(f"[REVIEW] Created tracking for booking {booking_id}, first follow-up: {(move_date + timedelta(days=3)).strftime('%Y-%m-%d')}")


def handler(event, context):
    """
    Main handler — processes DynamoDB stream events from movd_booked_jobs.
    
    For each new/modified booking record:
    1. Determines if it's a confirmed booking
    2. Creates box delivery order
    3. Creates client task timeline
    4. Creates review tracking record
    """
    records = event.get("Records", [])
    
    for record in records:
        # Only process INSERT events (new bookings)
        if record.get("eventName") not in ("INSERT", "MODIFY"):
            continue
        
        # Extract booking data from DynamoDB stream image
        new_image = record.get("dynamodb", {}).get("NewImage", {})
        if not new_image:
            continue
        
        # Convert DynamoDB format to plain dict (simplified)
        booking = {}
        for key, val in new_image.items():
            if "S" in val:
                booking[key] = val["S"]
            elif "N" in val:
                booking[key] = int(val["N"]) if "." not in val["N"] else float(val["N"])
            elif "BOOL" in val:
                booking[key] = val["BOOL"]
            elif "M" in val:
                booking[key] = val["M"]  # nested map — may need deeper parsing
        
        # Check if this is a confirmed booking
        status = booking.get("status", "")
        if status not in ("CONFIRMED", "BOOKED", "confirmed", "booked"):
            print(f"[SKIP] Booking status={status}, not confirmed")
            continue
        
        print(f"[PROCESS] New confirmed booking: {booking.get('bookingID', 'unknown')}")
        
        # Execute all three tasks
        create_box_delivery(booking)
        create_client_tasks(booking)
        create_review_record(booking)
    
    return {"statusCode": 200, "body": json.dumps({"processed": len(records)})}
