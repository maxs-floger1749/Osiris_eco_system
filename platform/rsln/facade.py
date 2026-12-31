import logging
from assistant_core import Assistant, AssistantUnavailable
from data_models import UserSettings

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
class AssistantFacade:
    def __init__(self, profile='default', knowledge_file="config/knowledge.json", theme=None, language = 'ru', brain=None):
      self.assistant = Assistant(profile=profile, knowledge_file=knowledge_file, theme=theme, language = language, brain=brain)
      self.theme = theme
      self.language = language

    async def handle_command(self, command):
        return await self.assistant.handle_command(command)
    async def add_knowledge(self, pattern, response):
        return await self.assistant.add_knowledge(pattern, response)
    async def set_reminder(self, reminder_text, reminder_time):
       return await self.assistant.set_reminder(reminder_text, reminder_time)
    async def get_reminders(self):
      return await self.assistant.get_reminders()
    async def set_alarm(self, alarm_time):
         return await self.assistant.set_alarm(alarm_time)
    async def create_note(self, title, text):
      return await self.assistant.create_note(title, text)
    async def get_notes(self):
      return await self.assistant.get_notes()
    async def delete_note(self, title):
      return await self.assistant.delete_note(title)
    async def create_calendar_event(self, name, time):
      return await self.assistant.create_calendar_event(name, time)
    async def get_calendar_events(self):
        return await self.assistant.get_calendar_events()
    def switch_profile(self, profile):
        return self.assistant.switch_profile(profile)
    def switch_language(self, language):
        return self.assistant.switch_language(language)
    def voice_status(self):
        return self.assistant.voice_status()

    async def record_audio_text(self):
        # A voice backend is optional and may be absent, misconfigured or down.
        # The text path must never depend on it, so every failure is reported as
        # one typed error the caller can catch, not as whatever the backend threw.
        try:
            return await self.assistant.record_audio_text()
        except AssistantUnavailable:
            raise
        except Exception as exc:
            raise AssistantUnavailable(f"voice input failed: {exc}") from exc