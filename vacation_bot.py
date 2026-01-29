#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Telegram бот для управления отпусками через Google Sheets
Компания: СТРОЙСВЯЗЬ
Год: 2026
"""

import logging
import os
import json
from datetime import datetime, timedelta
from typing import Optional, Dict, List

import gspread
from oauth2client.service_account import ServiceAccountCredentials
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
    CallbackQueryHandler,
)

# ═══════════════════════════════════════════════════════════════════════════
# ЛОГИРОВАНИЕ
# ═══════════════════════════════════════════════════════════════════════════

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════════════════
# КОНФИГУРАЦИЯ
# ═══════════════════════════════════════════════════════════════════════════

TELEGRAM_BOT_TOKEN = '7977366366:AAE-Jr18rfKVlX9UqO-o2SRA-lxp5WpDDUM'
GROUP_CHAT_ID = -1002913333350
SPREADSHEET_ID = '1kYfWSfzC1vdaB7AGvkJFialo2I9gKCWXdInl2wGh60o'

# Норма отпусков в РФ (дни)
RF_VACATION_NORM = 28

# Типы отпусков
VACATION_TYPES = ['Основной отпуск', 'Без сохранения зарплаты', 'Учебный', 'Болезнь']

# ═══════════════════════════════════════════════════════════════════════════
# Google Sheets подключение
# ═══════════════════════════════════════════════════════════════════════════

def get_gspread_client():
    """Подключение к Google Sheets через credentials.json"""
    try:
        # Пытаемся загрузить credentials.json из текущей папки
        if os.path.exists('credentials.json'):
            credentials = json.load(open('credentials.json'))
        else:
            # Или из переменной окружения
            creds_json = os.getenv('GOOGLE_CREDENTIALS_JSON')
            if not creds_json:
                logger.error("❌ credentials.json не найден и GOOGLE_CREDENTIALS_JSON не установлен")
                return None
            credentials = json.loads(creds_json)
        
        scope = [
            'https://www.googleapis.com/auth/spreadsheets',
            'https://www.googleapis.com/auth/drive'
        ]
        creds = ServiceAccountCredentials.from_json_keyfile_dict(credentials, scope)
        return gspread.authorize(creds)
    except Exception as e:
        logger.error(f"❌ Ошибка подключения к Google: {e}")
        return None

def get_worksheet(client, worksheet_name: str):
    """Получить лист таблицы по имени"""
    try:
        if not client:
            return None
        spreadsheet = client.open_by_key(SPREADSHEET_ID)
        return spreadsheet.worksheet(worksheet_name)
    except Exception as e:
        logger.error(f"❌ Ошибка получения листа '{worksheet_name}': {e}")
        return None

# ═══════════════════════════════════════════════════════════════════════════
# Функции работы с Google Sheets
# ═══════════════════════════════════════════════════════════════════════════

def get_employee_balance(client, telegram_id: str) -> Optional[Dict]:
    """Получить баланс дней отпуска сотрудника по telegram_id"""
    try:
        ws = get_worksheet(client, "Сотрудники")
        if not ws:
            return None
        
        records = ws.get_all_records()
        for record in records:
            if str(record.get('telegram_id', '')) == telegram_id:
                return {
                    'name': record.get('ФИО', 'Unknown'),
                    'balance_2026': int(record.get('Остаток_2026', 0) or 0),
                    'used_2026': int(record.get('Использовано_2026', 0) or 0),
                }
        return None
    except Exception as e:
        logger.error(f"❌ Ошибка получения баланса: {e}")
        return None

def add_vacation_request(client, telegram_id: str, name: str, date_start: str, 
                         date_end: str, days: int, vacation_type: str) -> bool:
    """Добавить новую заявку на отпуск"""
    try:
        ws = get_worksheet(client, "Заявки")
        if not ws:
            return False
        
        # Добавляем строку в конец таблицы
        new_row = [
            datetime.now().strftime("%d.%m.%Y"),  # Дата заявки
            telegram_id,  # telegram_id
            name,  # ФИО
            date_start,  # Дата начала
            date_end,  # Дата конца
            days,  # Кол-во дней
            vacation_type,  # Тип отпуска
            'На рассмотрении',  # Статус
            '',  # Комментарий
        ]
        ws.append_row(new_row)
        logger.info(f"✅ Заявка добавлена для {name}")
        return True
    except Exception as e:
        logger.error(f"❌ Ошибка добавления заявки: {e}")
        return False

def approve_request(client, request_id: int) -> bool:
    """Одобрить заявку на отпуск"""
    try:
        ws = get_worksheet(client, "Заявки")
        if not ws:
            return False
        
        # Находим и обновляем статус
        cell = ws.find(str(request_id))
        if cell:
            ws.update_cell(cell.row, 8, 'Одобрена')  # Столбец Статус
            logger.info(f"✅ Заявка #{request_id} одобрена")
            return True
        return False
    except Exception as e:
        logger.error(f"❌ Ошибка одобрения заявки: {e}")
        return False

def reject_request(client, request_id: int, reason: str = '') -> bool:
    """Отклонить заявку на отпуск"""
    try:
        ws = get_worksheet(client, "Заявки")
        if not ws:
            return False
        
        cell = ws.find(str(request_id))
        if cell:
            ws.update_cell(cell.row, 8, 'Отклонена')  # Статус
            if reason:
                ws.update_cell(cell.row, 9, reason)  # Комментарий
            logger.info(f"✅ Заявка #{request_id} отклонена")
            return True
        return False
    except Exception as e:
        logger.error(f"❌ Ошибка отклонения заявки: {e}")
        return False

def check_overlapping_vacations(client, date_start: str, date_end: str, 
                                exclude_telegram_id: str = None) -> List[str]:
    """Проверить пересечение отпусков с другими сотрудниками"""
    try:
        ws = get_worksheet(client, "Заявки")
        if not ws:
            return []
        
        records = ws.get_all_records()
        
        start = datetime.strptime(date_start, "%d.%m.%Y")
        end = datetime.strptime(date_end, "%d.%m.%Y")
        
        overlapping = []
        for record in records:
            if record.get('Статус', '').lower() != 'одобрена':
                continue
            
            if exclude_telegram_id and str(record.get('telegram_id', '')) == exclude_telegram_id:
                continue
            
            try:
                other_start = datetime.strptime(record.get('Дата_начала', '01.01.2026'), "%d.%m.%Y")
                other_end = datetime.strptime(record.get('Дата_конца', '01.01.2026'), "%d.%m.%Y")
                
                # Проверка пересечения дат
                if not (end < other_start or start > other_end):
                    overlapping.append(record.get('ФИО', 'Unknown'))
            except ValueError:
                continue
        
        return overlapping
    except Exception as e:
        logger.error(f"❌ Ошибка проверки пересечений: {e}")
        return []

# ═══════════════════════════════════════════════════════════════════════════
# Команды бота
# ═══════════════════════════════════════════════════════════════════════════

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Команда /start"""
    user = update.effective_user
    keyboard = [
        [InlineKeyboardButton("📅 Подать заявку на отпуск", callback_data='request_vacation')],
        [InlineKeyboardButton("💼 Мой баланс дней", callback_data='check_balance')],
        [InlineKeyboardButton("📋 История заявок", callback_data='view_requests')],
        [InlineKeyboardButton("❓ Справка", callback_data='help')],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await update.message.reply_text(
        f"👋 Привет, {user.first_name}!\n\n"
        "Я бот для управления отпусками в компании СТРОЙСВЯЗЬ.\n\n"
        "Что ты хочешь сделать?",
        reply_markup=reply_markup,
        parse_mode="Markdown"
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Команда /help"""
    await update.message.reply_text(
        "📖 **Справка по боту:**\n\n"
        "1️⃣ **/start** — главное меню\n"
        "2️⃣ **/balance** — проверить свой баланс дней\n"
        "3️⃣ **/request** — подать заявку на отпуск\n"
        "4️⃣ **/history** — посмотреть историю\n\n"
        "**Как подать заявку:**\n"
        "Напиши в этом чате:\n"
        "`01.03.2026 15.03.2026 Основной отпуск`\n\n"
        "Формат: `дата_начала дата_конца тип_отпуска`\n"
        "(Даты в формате ДД.МM.ГГГГ)\n\n"
        "**Типы отпусков:**\n"
        "• Основной отпуск\n"
        "• Без сохранения зарплаты\n"
        "• Учебный\n"
        "• Болезнь",
        parse_mode="Markdown"
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработка текстовых сообщений для заявок на отпуск"""
    user = update.effective_user
    text = update.message.text.strip()
    
    # Парсим сообщение: "01.03.2026 15.03.2026 Основной отпуск"
    parts = text.split()
    
    if len(parts) < 3:
        await update.message.reply_text(
            "❌ Неправильный формат!\n\n"
            "Используй: `01.03.2026 15.03.2026 Основной отпуск`"
        )
        return
    
    try:
        date_start = parts[0]
        date_end = parts[1]
        vacation_type = ' '.join(parts[2:])
        
        # Проверяем формат дат
        start_obj = datetime.strptime(date_start, "%d.%m.%Y")
        end_obj = datetime.strptime(date_end, "%d.%m.%Y")
        
        if start_obj > end_obj:
            await update.message.reply_text("❌ Дата начала не может быть больше даты конца!")
            return
        
        # Считаем дни (включая оба дня)
        days = (end_obj - start_obj).days + 1
        
        if days < 1 or days > RF_VACATION_NORM:
            await update.message.reply_text(
                f"❌ Количество дней должно быть от 1 до {RF_VACATION_NORM}!"
            )
            return
        
        # Получаем баланс сотрудника
        client = get_gspread_client()
        balance = get_employee_balance(client, str(user.id))
        
        if not balance:
            await update.message.reply_text(
                "❌ Ты не найден в системе!\n"
                "Обратись к администратору."
            )
            return
        
        if balance['balance_2026'] < days:
            await update.message.reply_text(
                f"❌ Недостаточно дней!\n"
                f"Твой баланс: {balance['balance_2026']} дней\n"
                f"Запрашиваешь: {days} дней"
            )
            return
        
        # Проверяем пересечения
        overlapping = check_overlapping_vacations(client, date_start, date_end, str(user.id))
        if overlapping:
            await update.message.reply_text(
                f"⚠️ **Внимание!** В эти даты отпуск берут:\n\n" + 
                '\n'.join([f"• {name}" for name in overlapping]) +
                f"\n\nПродолжить отправку заявки?"
            )
        
        # Добавляем заявку
        success = add_vacation_request(
            client,
            str(user.id),
            balance['name'],
            date_start,
            date_end,
            days,
            vacation_type
        )
        
        if success:
            await update.message.reply_text(
                f"✅ Заявка подана!\n\n"
                f"📅 Дата: {date_start} — {date_end}\n"
                f"📊 Дней: {days}\n"
                f"🏷️ Тип: {vacation_type}\n\n"
                f"Статус: На рассмотрении ⏳"
            )
            
            # Отправляем уведомление в группу
            await context.bot.send_message(
                chat_id=GROUP_CHAT_ID,
                text=f"📧 **Новая заявка на отпуск**\n\n"
                f"👤 {balance['name']}\n"
                f"📅 {date_start} — {date_end} ({days} дней)\n"
                f"🏷️ Тип: {vacation_type}",
                parse_mode="Markdown"
            )
        else:
            await update.message.reply_text("❌ Ошибка при добавлении заявки!")
    
    except ValueError:
        await update.message.reply_text(
            "❌ Неверный формат даты!\n"
            "Используй формат: ДД.МM.ГГГГ"
        )
    except Exception as e:
        logger.error(f"❌ Ошибка обработки сообщения: {e}")
        await update.message.reply_text("❌ Произошла ошибка!")

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Обработка кнопок"""
    query = update.callback_query
    await query.answer()
    
    user = update.effective_user
    client = get_gspread_client()
    
    if query.data == 'request_vacation':
        await query.edit_message_text(
            text="📝 Отправь заявку в формате:\n"
            "`01.03.2026 15.03.2026 Основной отпуск`\n\n"
            "Даты в формате ДД.МM.ГГГГ",
            parse_mode="Markdown"
        )
    
    elif query.data == 'check_balance':
        balance = get_employee_balance(client, str(user.id))
        if balance:
            available = balance['balance_2026'] - balance['used_2026']
            await query.edit_message_text(
                text=f"💼 **Твой баланс дней:**\n\n"
                f"Имя: {balance['name']}\n"
                f"Всего дней: {balance['balance_2026']}\n"
                f"Использовано: {balance['used_2026']}\n"
                f"Доступно: {available}",
                parse_mode="Markdown"
            )
        else:
            await query.edit_message_text(text="❌ Данные не найдены!")
    
    elif query.data == 'view_requests':
        await query.edit_message_text(text="📋 История заявок открывается в таблице")
    
    elif query.data == 'help':
        await query.edit_message_text(
            text="📖 **Справка**\n\n"
            "Используй `/help` для подробной справки",
            parse_mode="Markdown"
        )

# ═══════════════════════════════════════════════════════════════════════════
# Главная функция
# ═══════════════════════════════════════════════════════════════════════════

def main():
    """Запуск бота"""
    # Создаём приложение
    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    
    # Обработчики команд
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    
    # Обработчик кнопок
    application.add_handler(CallbackQueryHandler(button_callback))
    
    # Обработчик текстовых сообщений
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Запускаем бота
    logger.info("🤖 Бот запущен!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
