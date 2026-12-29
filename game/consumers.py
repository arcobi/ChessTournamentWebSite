import json
from channels.consumer import AsyncConsumer
from channels.db import database_sync_to_async

from .models import Game
from user.models import Player


class GameConsumer(AsyncConsumer):
    #handles chess games
    async def websocket_connect(self, event):
        user = self.scope["user"]
        game_id = self.scope["url_route"]["kwargs"]["pk"]
        game = await self.get_game(game_id)
        if game is None:
            await self.send({
                "type": "websocket.close",
                "code": 4404
            })
            return
        self.game_id = game_id
        self.group_name = "game_%s" % game_id
        await self.channel_layer.group_add(
            self.group_name,
            self.channel_name
        )
        await self.send({
            "type": "websocket.accept"
        })
        await self.set_online_status(user.pk, True)
        game, _ = await self.apply_game_action(game_id, user, "request-result")
        json_response = await self.get_game_update(game, is_initial=True)
        await self.send({
            "type": "websocket.send",
            "text": json_response
        })

    async def websocket_receive(self, event):
        user = self.scope["user"]
        event_json = json.loads(event["text"])
        game_id = self.scope["url_route"]["kwargs"]["pk"]
        header = event_json.get("header-content")

        if header:
            game, changed = await self.apply_game_action(game_id, user, header)
            should_broadcast = changed or header == "request-result"
        else:
            last_move = event_json.get("last_move")
            move_count = event_json.get("move_count")
            if not last_move or move_count is None:
                return
            game, should_broadcast = await self.play_game_move(game_id, user, str(last_move), move_count)

        if should_broadcast:
            json_response = await self.get_game_update(game)
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "move_message",
                    "text": json_response
                }
            )

    async def move_message(self, event):
        await self.send({
            "type": "websocket.send",
            "text": event["text"]
        })

    async def websocket_disconnect(self, event):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name,
                self.channel_name
            )
            await self.set_online_status(self.scope["user"].pk, False)

    @database_sync_to_async
    def set_online_status(self, player_id, status):
        Player.objects.filter(pk=player_id).update(online=status)

    @database_sync_to_async
    def get_game(self, pk):
        try:
            return Game.objects.select_related(
                "white_player", "black_player", "draw_offer_by", "tournament"
            ).get(code=pk)
        except (Game.DoesNotExist, ValueError):
            return None

    @database_sync_to_async
    def play_game_move(self, pk, player, raw_move, move_count):
        return Game.play_move(pk, player, raw_move, move_count)

    @database_sync_to_async
    def apply_game_action(self, pk, player, header):
        return Game.apply_action(pk, player, header)

    @database_sync_to_async
    def get_game_update(self, game, is_initial=False):
        time_white, time_black = game.get_live_times()
        response = {
            "white": game.white_player.username,
            "black": game.black_player.username,
            "time_white": time_white,
            "time_black": time_black,
            "is_white_moving": game.is_white_moving,
            "total_duration": game.total_duration,
            "increment": game.increment,
            "is_started": game.started,
            "start_time": game.start_timer,
            "result": game.result,
            "draw_offer_by": game.draw_offer_by.username if game.draw_offer_by else None,
            "moves": game.get_moves_san(),
            "initial": is_initial,
        }
        return json.dumps(response)
