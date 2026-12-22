def compare_count(request):
    return {"compare_count": len(request.session.get("compare_codes", []))} if hasattr(request, "session") else {}
