import datetime
import os
import re
import sys

import pandas as pd
import streamlit as st
from pypdf import PdfReader


# Helper 1: Check if a string is a clock time or time range (e.g., "9:30 AM - 11:00 AM")
def is_time_string(text):
    text_clean = str(text).strip()
    time_pattern = (
        r"\b\d{1,2}[:.]\d{2}\s*(?:AM|PM)?"
        r"(?:\s*(?:[-–]|to)\s*\d{1,2}[:.]\d{2}\s*(?:AM|PM)?)?\b"
    )
    return bool(re.fullmatch(time_pattern, text_clean, flags=re.IGNORECASE))


# Helper 2: Check if a subject/label itself represents a holiday or free day
def is_holiday_text(text):
    text_clean = str(text).strip()
    holiday_pattern = r"^(?:holiday|holidays|no\s*exam|study\s*leave|prep(?:aration)?\s*leave|free\s*day|vacation|festival|sunday|saturday)$"
    if re.fullmatch(holiday_pattern, text_clean, flags=re.IGNORECASE):
        return True
    # Also catch short phrases like "College Holiday" or "Festival Holiday"
    if len(text_clean.split()) <= 3 and re.search(
        r"\b(?:holiday|holidays|no\s*exam|study\s*leave|prep(?:aration)?\s*leave|free\s*day)\b",
        text_clean,
        flags=re.IGNORECASE,
    ):
        return True
    return False


# Helper 3: Parse ANY date format and return (parsed_date, matched_substring)
def extract_date_from_text(val):
    if isinstance(val, (datetime.datetime, datetime.date, pd.Timestamp)):
        if pd.isna(val):
            return None, ""
        return pd.to_datetime(val).date(), str(val)

    text = str(val).strip()
    if text == "" or text.lower() == "nan":
        return None, ""

    patterns = [
        r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{2,4}\b",
        r"\b\d{1,2}(?:st|nd|rd|th)?[\s,-]+[A-Za-z]{3,9}[\s,.-]+\d{2,4}\b",
        r"\b[A-Za-z]{3,9}[\s.-]+\d{1,2}(?:st|nd|rd|th)?[\s,.-]+\d{2,4}\b",
        r"\b\d{1,2}(?:st|nd|rd|th)?[\s,-]+[A-Za-z]{3,9}\b",
        r"\b[A-Za-z]{3,9}[\s.-]+\d{1,2}(?:st|nd|rd|th)?\b",
        r"\b\d{1,2}[-/]\d{1,2}\b",
    ]

    for pat in patterns:
        match = re.search(pat, text, flags=re.IGNORECASE)
        if match:
            raw_match = match.group(0)
            cleaned = re.sub(
                r"(\d)(st|nd|rd|th)\b", r"\1", raw_match, flags=re.IGNORECASE
            )

            has_year = (
                bool(re.search(r"\b\d{4}\b", cleaned))
                or len(re.findall(r"[-/.]", cleaned)) >= 2
            )
            parse_target = (
                cleaned if has_year else f"{cleaned} {datetime.date.today().year}"
            )

            for day_first in [True, False]:
                try:
                    dt = pd.to_datetime(parse_target, dayfirst=day_first)
                    if not pd.isna(dt):
                        parsed_date = dt.date()
                        if not has_year and parsed_date < datetime.date.today():
                            try:
                                parsed_date = parsed_date.replace(
                                    year=parsed_date.year + 1
                                )
                            except ValueError:
                                parsed_date = parsed_date.replace(
                                    year=parsed_date.year + 1, day=28
                                )
                        return parsed_date, raw_match
                except Exception:
                    continue

    return None, ""


# Helper 4: Automatically extract (Subject, Exam Date) pairs from uploaded file
def extract_exam_schedule(df_raw, extracted_text):
    extracted_list = []
    ignore_words = {
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "mon", "tue", "wed", "thu", "fri", "sat", "sun",
        "subject", "subjects", "course", "course name", "paper", "date", "exam",
        "exam date", "timings", "timing", "time", "session", "sl", "sl no", "s.no", "sno",
        "morning", "afternoon", "fn", "an",
    }

    # Case 1: Excel or CSV table
    if df_raw is not None:
        subject_col = None
        for col in df_raw.columns:
            col_lower = str(col).strip().lower()
            if any(k in col_lower for k in ["subject", "course", "paper", "title"]):
                subject_col = col
                break

        for _, row in df_raw.iterrows():
            found_date = None
            found_subject = None

            for val in row:
                parsed_date, _ = extract_date_from_text(val)
                if parsed_date:
                    found_date = parsed_date
                    break

            if subject_col is not None:
                sub_val = str(row[subject_col]).strip()
                if (
                    sub_val
                    and sub_val.lower() != "nan"
                    and sub_val.lower() not in ignore_words
                    and not is_holiday_text(sub_val)
                ):
                    found_subject = sub_val
            else:
                for val in row:
                    val_str = str(val).strip()
                    if val_str == "" or val_str.lower() == "nan":
                        continue
                    parsed_d, _ = extract_date_from_text(val)
                    if parsed_d is not None:
                        continue
                    if is_time_string(val_str):
                        continue
                    if is_holiday_text(val_str):
                        continue
                    if val_str.replace(".", "", 1).isdigit():
                        continue
                    if val_str.lower() in ignore_words:
                        continue

                    found_subject = val_str
                    break

            if found_subject and found_date:
                extracted_list.append(
                    {
                        "name": found_subject,
                        "difficulty": 3,
                        "exam_date": found_date,
                    }
                )

    # Case 2: PDF text lines
    else:
        weekdays = [
            "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
            "mon", "tue", "wed", "thu", "fri", "sat", "sun",
        ]
        for line in extracted_text.splitlines():
            parsed_date, raw_match = extract_date_from_text(line)
            if parsed_date:
                clean_sub = line.replace(raw_match, "")
                clean_sub = re.sub(
                    r"\b\d{1,2}[:.]\d{2}\s*(?:AM|PM)?(?:\s*(?:[-–]|to)\s*\d{1,2}[:.]\d{2}\s*(?:AM|PM)?)?\b",
                    "",
                    clean_sub,
                    flags=re.IGNORECASE,
                )
                for day in weekdays:
                    clean_sub = re.sub(
                        rf"\b{day}\b", "", clean_sub, flags=re.IGNORECASE
                    )
                clean_sub = re.sub(r"^\d+[\s.)-]*", "", clean_sub).strip(
                    " :-|,.\t()[]"
                )

                if (
                    clean_sub
                    and len(clean_sub) >= 2
                    and clean_sub.lower() not in ignore_words
                    and not is_holiday_text(clean_sub)
                ):
                    extracted_list.append(
                        {
                            "name": clean_sub,
                            "difficulty": 3,
                            "exam_date": parsed_date,
                        }
                    )

    return extracted_list


# Helper 5: Split long study sessions into chunks with 15-min short breaks
def add_study_blocks_with_breaks(
    schedule_rows,
    current_dt,
    label,
    total_mins,
    priority_score,
    date_str=None,
    day_type=None,
    max_block_mins=90,
    break_mins=15,
):
    remaining = total_mins
    while remaining > 0:
        chunk = min(remaining, max_block_mins)
        end_dt = current_dt + datetime.timedelta(minutes=chunk)

        row = {
            "Time Slot": f"{current_dt.strftime('%I:%M %p')} - {end_dt.strftime('%I:%M %p')}",
            "Activity": label,
            "Duration": f"{chunk} mins",
            "Priority Score": priority_score,
        }
        if date_str is not None:
            row = {"Date": date_str, "Day Type": day_type, **row}
        schedule_rows.append(row)

        current_dt = end_dt
        remaining -= chunk

        if remaining > 0:
            break_end = current_dt + datetime.timedelta(minutes=break_mins)
            break_row = {
                "Time Slot": f"{current_dt.strftime('%I:%M %p')} - {break_end.strftime('%I:%M %p')}",
                "Activity": "☕ Short Break",
                "Duration": f"{break_mins} mins",
                "Priority Score": "-",
            }
            if date_str is not None:
                break_row = {"Date": date_str, "Day Type": day_type, **break_row}
            schedule_rows.append(break_row)
            current_dt = break_end

    return current_dt


def main():
    # Page setup (must be the first Streamlit command)
    st.set_page_config(
        page_title="Automated Study Planner", page_icon="📅", layout="wide"
    )

    # Session state initialization
    if "casual_subjects" not in st.session_state:
        st.session_state.casual_subjects = []
    if "exam_subjects" not in st.session_state:
        st.session_state.exam_subjects = []
    if "last_uploaded_file" not in st.session_state:
        st.session_state.last_uploaded_file = None
    if "file_upload_id" not in st.session_state:
        st.session_state.file_upload_id = 0
    if "casual_input_key" not in st.session_state:
        st.session_state.casual_input_key = 0
    if "generated_plan" not in st.session_state:
        st.session_state.generated_plan = None

    # --- HEADER SECTION ---
    st.title("🎓 Automated Study Planner")
    st.subheader("1st Semester CSE · Smart Priority-Based Timetable")
    st.markdown("---")

    # --- MODE SELECTION ---
    st.header("🎯 Choose Your Preparation Mode")
    study_mode = st.radio(
        "Select how you want to plan your studies:",
        [
            "1️⃣ Casual Preparation (Before Exams — No Timetable Needed)",
            "2️⃣ Exam Preparation Mode (Daily Setter)",
            "3️⃣ Exam Preparation Mode (Till Exams)",
        ],
    )

    is_casual_mode = study_mode.startswith("1️⃣")
    is_daily_exam_mode = study_mode.startswith("2️⃣")
    is_till_exams_mode = study_mode.startswith("3️⃣")

    subjects_key = "casual_subjects" if is_casual_mode else "exam_subjects"
    mode_tag = (
        "casual"
        if is_casual_mode
        else ("exam_daily" if is_daily_exam_mode else "exam_till")
    )
    ready_to_plan = False
    free_hours_today = 3.0

    st.markdown("---")

    # --- STEP 1: CONDITIONAL INPUT BASED ON MODE ---
    if is_casual_mode:
        st.header("1️⃣ Casual Daily Study Setup")
        st.info(
            "💡 Casual Mode: No timetable required! Enter the subjects you find difficult "
            "to manage, and we will allocate more daily time to them."
        )
        free_hours_today = st.number_input(
            "🕒 How many hours per day do you want to dedicate to casual study?",
            min_value=0.5,
            max_value=12.0,
            value=3.0,
            step=0.5,
        )
        ready_to_plan = True

    else:
        st.header("1️⃣ Upload Your Exam Timetable (Compulsory)")
        if is_till_exams_mode:
            st.warning(
                "⚠️ Exam Preparation Mode (Till Exams): Upload your exam timetable (.pdf, .xlsx, or .csv). "
                "Rows marked as 'Holiday' are automatically treated as free days (no exam). "
                "A full day-by-day plan will be built from your start date until the last exam!"
            )
        else:
            st.warning(
                "⚠️ Exam Preparation Mode (Daily Setter): Upload your exam timetable (.pdf, .xlsx, or .csv). "
                "Subjects and dates in ANY format will be detected automatically (holidays are skipped)!"
            )

        uploaded_file = st.file_uploader(
            "Choose Exam Timetable File", type=["pdf", "xlsx", "csv"]
        )

        if uploaded_file is not None:
            file_name = uploaded_file.name.lower()
            extracted_text = ""
            df_raw = None
            read_ok = True

            try:
                if file_name.endswith(".pdf"):
                    reader = PdfReader(uploaded_file)
                    for page in reader.pages:
                        page_text = page.extract_text()
                        if page_text:
                            extracted_text += page_text + "\n"
                elif file_name.endswith(".xlsx"):
                    df_raw = pd.read_excel(uploaded_file)
                    extracted_text = df_raw.to_string()
                elif file_name.endswith(".csv"):
                    df_raw = pd.read_csv(uploaded_file)
                    extracted_text = df_raw.to_string()
            except ImportError as exc:
                read_ok = False
                st.error(
                    f"Missing library to read this file ({exc}). "
                    "Install it with: `python -m pip install openpyxl pypdf`"
                )
            except Exception as exc:
                read_ok = False
                st.error(f"Could not read '{uploaded_file.name}': {exc}")

            if read_ok:
                st.success(f"🎉 '{uploaded_file.name}' uploaded successfully!")
                ready_to_plan = True

                file_sig = (uploaded_file.name, uploaded_file.size)
                if st.session_state.last_uploaded_file != file_sig:
                    auto_subjects = extract_exam_schedule(df_raw, extracted_text)
                    st.session_state.file_upload_id += 1
                    st.session_state.generated_plan = None
                    if len(auto_subjects) > 0:
                        st.session_state.exam_subjects = auto_subjects
                        st.info(
                            f"📅 Automatically extracted **{len(auto_subjects)} exam subjects** "
                            "(any 'Holiday' rows were automatically treated as free days)!"
                        )
                    else:
                        st.session_state.exam_subjects = []
                        st.warning(
                            "⚠️ Could not detect exam subjects/dates automatically. "
                            "Check the extracted content below or add subjects manually."
                        )
                    st.session_state.last_uploaded_file = file_sig

                with st.expander("📄 View Uploaded File Content"):
                    if df_raw is not None:
                        st.dataframe(df_raw)
                    elif extracted_text.strip() != "":
                        st.text(extracted_text)
                    else:
                        st.write("Scanned/image PDF uploaded (no selectable text found).")

                free_hours_today = st.number_input(
                    "🕒 How many free hours per day can you study?",
                    min_value=0.5,
                    max_value=16.0,
                    value=5.0,
                    step=0.5,
                )

    st.markdown("---")

    # --- STEP 2: SUBJECTS & DIFFICULTY ---
    if ready_to_plan:
        active_subjects = st.session_state[subjects_key]

        if is_casual_mode:
            st.header("2️⃣ Enter Subjects & Difficulty Levels")
            c1, c2 = st.columns(2)
            sub_name = c1.text_input(
                "Subject Name (especially subjects you cannot manage easily)",
                key=f"sub_input_{st.session_state.casual_input_key}",
            )
            difficulty = c2.slider(
                "How difficult is this subject for you? (1 = Easy, 5 = Very Hard)",
                1,
                5,
                4,
                key=f"diff_input_{st.session_state.casual_input_key}",
            )
            exam_date = datetime.date.today() + datetime.timedelta(days=30)

            if st.button("➕ Add Subject"):
                if sub_name.strip() != "":
                    active_subjects.append(
                        {
                            "name": sub_name.strip(),
                            "difficulty": difficulty,
                            "exam_date": exam_date,
                        }
                    )
                    st.session_state.casual_input_key += 1
                    st.session_state.generated_plan = None
                    st.rerun()
                else:
                    st.warning("Please enter a subject name first.")
        else:
            st.header("2️⃣ Review Subjects & Set Difficulty Levels")
            st.write(
                "Subjects and exam dates were fetched from your uploaded file "
                "(any holiday rows were skipped automatically; you can edit any item below):"
            )

            uid = st.session_state.file_upload_id
            for i in range(len(active_subjects)):
                s = active_subjects[i]
                col1, col2, col3 = st.columns([2.5, 1.5, 3])
                active_subjects[i]["name"] = col1.text_input(
                    f"Subject {i + 1}",
                    value=s["name"],
                    key=f"sub_name_{uid}_{i}",
                )
                active_subjects[i]["exam_date"] = col2.date_input(
                    f"Exam Date {i + 1}",
                    value=s["exam_date"],
                    key=f"exam_date_{uid}_{i}",
                )
                active_subjects[i]["difficulty"] = col3.slider(
                    f"Difficulty for {active_subjects[i]['name'] or f'Subject {i + 1}'} (1-5)",
                    min_value=1,
                    max_value=5,
                    value=s["difficulty"],
                    key=f"diff_{uid}_{i}",
                )

            with st.expander("➕ Add a Missing Subject Manually"):
                mc1, mc2, mc3 = st.columns([2.5, 1.5, 2])
                manual_name = mc1.text_input("Subject Name", key=f"manual_sub_{uid}")
                manual_date = mc2.date_input(
                    "Exam Date",
                    value=datetime.date.today() + datetime.timedelta(days=7),
                    key=f"manual_date_{uid}",
                )
                manual_diff = mc3.slider(
                    "Difficulty (1-5)", 1, 5, 3, key=f"manual_diff_{uid}"
                )
                if st.button("Add Manual Subject"):
                    if is_holiday_text(manual_name):
                        st.info(
                            "Holidays are automatically treated as free days (no exam) and don't need to be added as subjects."
                        )
                    elif manual_name.strip():
                        active_subjects.append(
                            {
                                "name": manual_name.strip(),
                                "difficulty": manual_diff,
                                "exam_date": manual_date,
                            }
                        )
                        st.session_state.generated_plan = None
                        st.rerun()
                    else:
                        st.warning("Please enter a subject name first.")

        # Display Priority Table (exclude anything manually renamed to "Holiday")
        valid_subjects = [
            s
            for s in active_subjects
            if s["name"].strip() != ""
            and (is_casual_mode or not is_holiday_text(s["name"]))
        ]

        if len(valid_subjects) > 0:
            st.write("### 📚 Your Subjects & Priority Ranking")
            sub_table = []
            today = datetime.date.today()

            for s in valid_subjects:
                if is_casual_mode:
                    priority = float(s["difficulty"])
                    sub_table.append(
                        {
                            "Subject": s["name"].strip(),
                            "Difficulty (1-5)": s["difficulty"],
                            "Status": (
                                "Needs Extra Focus"
                                if s["difficulty"] >= 4
                                else "Regular Practice"
                            ),
                            "Priority Score": priority,
                        }
                    )
                else:
                    days_left = max(1, (s["exam_date"] - today).days)
                    priority = round(s["difficulty"] / days_left, 2)
                    sub_table.append(
                        {
                            "Subject": s["name"].strip(),
                            "Difficulty (1-5)": s["difficulty"],
                            "Exam Date (From File)": str(s["exam_date"]),
                            "Days Left": days_left,
                            "Priority Score": priority,
                        }
                    )

            st.table(pd.DataFrame(sub_table))

            if st.button("🗑️ Clear All Subjects"):
                st.session_state[subjects_key] = []
                if not is_casual_mode:
                    st.session_state.last_uploaded_file = None
                    st.session_state.file_upload_id += 1
                st.session_state.generated_plan = None
                st.rerun()

            st.markdown("---")

            # --- STEP 3: GENERATE AUTOMATED STUDY TIMETABLE ---
            st.header("3️⃣ Your Generated Study Timetable")

            if is_till_exams_mode:
                c_date, c_exam_time, c_hol_time = st.columns(3)
                plan_start_date = c_date.date_input(
                    "📅 Start planning from date:",
                    value=today,
                )
                exam_day_start_time = c_exam_time.time_input(
                    "🕒 Study start time on exam days (after exam):",
                    value=datetime.time(14, 0),  # 2:00 PM
                )
                holiday_start_time = c_hol_time.time_input(
                    "🕒 Study start time on holidays / non-exam days:",
                    value=datetime.time(9, 0),  # 9:00 AM
                )

                st.caption(
                    "📌 Rules applied: Any 'Holiday' in the timetable is treated as a free/prep day (no exam) starting at 9:00 AM. "
                    "On the day right before an exam, you study ONLY that exam's subject. "
                    "On actual exam days, studying starts after your exam (default 2:00 PM), with 15-min short breaks after every 90 mins of study."
                )

                if st.button("🚀 Generate Full Timetable Till Exams", type="primary"):
                    last_exam_date = max(s["exam_date"] for s in valid_subjects)

                    if plan_start_date > last_exam_date:
                        st.error(
                            "Start date is after the last exam date. Please pick an earlier start date."
                        )
                    else:
                        exam_dates_set = {s["exam_date"] for s in valid_subjects}
                        schedule_rows = []
                        chart_rows = []
                        current_date = plan_start_date

                        while current_date <= last_exam_date:
                            date_str = current_date.strftime("%d-%m-%Y (%a)")
                            next_day = current_date + datetime.timedelta(days=1)
                            is_exam_day = current_date in exam_dates_set
                            day_type = (
                                "Exam Day" if is_exam_day else "Holiday / Free Day"
                            )
                            day_start_time = (
                                exam_day_start_time
                                if is_exam_day
                                else holiday_start_time
                            )

                            todays_exams = [
                                s["name"].strip()
                                for s in valid_subjects
                                if s["exam_date"] == current_date
                            ]
                            if todays_exams:
                                schedule_rows.append(
                                    {
                                        "Date": date_str,
                                        "Day Type": day_type,
                                        "Time Slot": "Morning",
                                        "Activity": f"📝 EXAM: {', '.join(todays_exams)}",
                                        "Duration": "-",
                                        "Priority Score": "-",
                                    }
                                )

                            upcoming_after_today = [
                                s
                                for s in valid_subjects
                                if s["exam_date"] > current_date
                            ]
                            if not upcoming_after_today:
                                current_date += datetime.timedelta(days=1)
                                continue

                            tomorrow_exams = [
                                s
                                for s in upcoming_after_today
                                if s["exam_date"] == next_day
                            ]

                            if tomorrow_exams:
                                day_items = [
                                    {
                                        "Subject": s["name"].strip(),
                                        "Priority Score": float(s["difficulty"]),
                                        "Note": "Next-Day Exam Focus",
                                    }
                                    for s in tomorrow_exams
                                ]
                            else:
                                day_items = []
                                for s in upcoming_after_today:
                                    days_left = max(
                                        1, (s["exam_date"] - current_date).days
                                    )
                                    day_items.append(
                                        {
                                            "Subject": s["name"].strip(),
                                            "Priority Score": round(
                                                s["difficulty"] / days_left, 2
                                            ),
                                            "Note": "",
                                        }
                                    )

                            total_priority = sum(
                                item["Priority Score"] for item in day_items
                            )
                            sorted_items = sorted(
                                day_items,
                                key=lambda x: x["Priority Score"],
                                reverse=True,
                            )
                            current_dt = datetime.datetime.combine(
                                current_date, day_start_time
                            )

                            for idx, item in enumerate(sorted_items):
                                share = item["Priority Score"] / total_priority
                                mins = round(share * free_hours_today * 60)
                                chart_rows.append(
                                    {"Subject": item["Subject"], "Minutes": mins}
                                )

                                if mins > 0:
                                    label = f"📖 Study {item['Subject']}"
                                    if item["Note"]:
                                        label += f" ({item['Note']})"

                                    current_dt = add_study_blocks_with_breaks(
                                        schedule_rows=schedule_rows,
                                        current_dt=current_dt,
                                        label=label,
                                        total_mins=mins,
                                        priority_score=item["Priority Score"],
                                        date_str=date_str,
                                        day_type=day_type,
                                        max_block_mins=90,
                                        break_mins=15,
                                    )

                                    if idx < len(sorted_items) - 1:
                                        break_end = current_dt + datetime.timedelta(
                                            minutes=15
                                        )
                                        schedule_rows.append(
                                            {
                                                "Date": date_str,
                                                "Day Type": day_type,
                                                "Time Slot": f"{current_dt.strftime('%I:%M %p')} - {break_end.strftime('%I:%M %p')}",
                                                "Activity": "☕ Short Break",
                                                "Duration": "15 mins",
                                                "Priority Score": "-",
                                            }
                                        )
                                        current_dt = break_end

                            current_date += datetime.timedelta(days=1)

                        st.session_state.generated_plan = {
                            "mode": mode_tag,
                            "schedule_df": pd.DataFrame(schedule_rows),
                            "chart_df": pd.DataFrame(chart_rows),
                            "file_name": "Full_Exam_Study_Plan.csv",
                        }
                        st.balloons()

            else:
                default_start = (
                    datetime.time(18, 0) if is_casual_mode else datetime.time(16, 0)
                )
                start_time_input = st.time_input(
                    "What time do you want to start studying?", default_start
                )

                if st.button("🚀 Generate Smart Timetable", type="primary"):
                    total_priority = sum(item["Priority Score"] for item in sub_table)
                    if total_priority <= 0:
                        st.error("Total priority score must be greater than 0.")
                    else:
                        sorted_subs = sorted(
                            sub_table, key=lambda x: x["Priority Score"], reverse=True
                        )
                        schedule_rows = []
                        chart_rows = []
                        current_dt = datetime.datetime.combine(today, start_time_input)

                        for i, item in enumerate(sorted_subs):
                            share = item["Priority Score"] / total_priority
                            mins = round(share * free_hours_today * 60)
                            chart_rows.append(
                                {"Subject": item["Subject"], "Minutes": mins}
                            )

                            if mins > 0:
                                current_dt = add_study_blocks_with_breaks(
                                    schedule_rows=schedule_rows,
                                    current_dt=current_dt,
                                    label=f"📖 Study {item['Subject']}",
                                    total_mins=mins,
                                    priority_score=item["Priority Score"],
                                    max_block_mins=90,
                                    break_mins=15,
                                )

                                if i < len(sorted_subs) - 1:
                                    break_end = current_dt + datetime.timedelta(
                                        minutes=15
                                    )
                                    schedule_rows.append(
                                        {
                                            "Time Slot": f"{current_dt.strftime('%I:%M %p')} - {break_end.strftime('%I:%M %p')}",
                                            "Activity": "☕ Short Break",
                                            "Duration": "15 mins",
                                            "Priority Score": "-",
                                        }
                                    )
                                    current_dt = break_end

                        st.session_state.generated_plan = {
                            "mode": mode_tag,
                            "schedule_df": pd.DataFrame(schedule_rows),
                            "chart_df": pd.DataFrame(chart_rows),
                            "file_name": "Smart_Study_Plan.csv",
                        }
                        st.balloons()

            plan = st.session_state.generated_plan
            if plan and plan["mode"] == mode_tag:
                final_df = plan["schedule_df"]
                st.dataframe(final_df)

                chart_title = (
                    "📊 Total Study Time Distribution Till Exams (Minutes)"
                    if is_till_exams_mode
                    else "📊 Study Time Distribution (Minutes)"
                )
                st.subheader(chart_title)
                if not plan["chart_df"].empty:
                    chart_grouped = (
                        plan["chart_df"]
                        .groupby("Subject", sort=False)["Minutes"]
                        .sum()
                    )
                    st.bar_chart(chart_grouped)

                csv_output = final_df.to_csv(index=False).encode("utf-8")
                st.download_button(
                    label="📥 Download Timetable as CSV",
                    data=csv_output,
                    file_name=plan["file_name"],
                    mime="text/csv",
                )


# --- AUTO-LAUNCH STREAMLIT WHEN RUNNING VIA VS CODE PLAY BUTTON ---
if __name__ == "__main__":
    from streamlit import runtime
    from streamlit.web import cli as stcli

    if runtime.exists():
        main()
    else:
        sys.argv = ["streamlit", "run", os.path.abspath(__file__)]
        sys.exit(stcli.main())