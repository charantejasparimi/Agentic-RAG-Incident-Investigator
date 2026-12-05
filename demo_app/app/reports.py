def monthly_summary(orders):
    return {"count": len(orders), "total": sum(o["total"] for o in orders)}
