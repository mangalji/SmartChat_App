from django.shortcuts import redirect, render


def landing(request):
    """Marketing page for visitors; signed-in users go straight to their chats."""
    if request.user.is_authenticated:
        return redirect('chat:index')
    return render(request, 'landing.html')
