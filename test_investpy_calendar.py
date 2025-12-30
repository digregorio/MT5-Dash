"""Test investpy economic calendar fetch"""
import investpy
from datetime import datetime, timedelta

# Get this week's range
today = datetime.now()
# Start from Monday of this week
start_of_week = today - timedelta(days=today.weekday())
end_of_week = start_of_week + timedelta(days=6)

from_date = start_of_week.strftime('%d/%m/%Y')
to_date = end_of_week.strftime('%d/%m/%Y')

print(f"Fetching calendar from {from_date} to {to_date}")

try:
    # Countries matching your iframe: US, EU, UK, Japan, Switzerland, Australia, Canada, China
    # importance: 2 = medium, 3 = high (matching your iframe &importance=2,3)
    calendar = investpy.economic_calendar(
        time_zone='GMT -3:00',  # Brazil timezone
        countries=['united states', 'euro zone', 'united kingdom', 'japan', 
                   'switzerland', 'australia', 'canada', 'china'],
        importances=['high', 'medium'],
        from_date=from_date,
        to_date=to_date
    )
    print(f"Found {len(calendar)} events")
    print(calendar.head(10))
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()
