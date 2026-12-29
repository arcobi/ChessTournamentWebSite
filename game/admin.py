from django.contrib import admin

from .models import Analysis, Game, Move

admin.site.register(Game)
admin.site.register(Move)
admin.site.register(Analysis)
