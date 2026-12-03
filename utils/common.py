from datetime import timedelta

def get_friday_of_week(date_obj):
    """해당 날짜가 포함된 주의 금요일 날짜 반환"""
    # 0:월, 1:화, 2:수, 3:목, 4:금, 5:토, 6:일
    days_to_friday = 4 - date_obj.weekday()
    return (date_obj + timedelta(days=days_to_friday)).strftime('%Y-%m-%d')
