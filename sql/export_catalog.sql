-- Выгрузка каталога «Альфа-Курса» в catalog.csv (PostgreSQL)
-- Запуск: pgAdmin → Query Tool → выполнить → Save results to file → catalog.csv
-- Темы: основная тема материала из Topics (через ContentSettings);
-- у уроков без своей темы берётся тема курса.
-- Удалённые материалы и разделы курсов (Lessons.IsGroup) исключены.
-- Ссылки ведут на публичный сайт kurs.alfabank.ru; у уроков — на страницу курса.

WITH topic_of AS (           -- основная тема каждого материала
    SELECT DISTINCT ON (cs."EntityId")
           cs."EntityId" AS entity_id, t."Title"::text AS topic
    FROM "ContentSettings" cs
    JOIN "ContentSettingsTopics" cst ON cst."ContentSettingsId" = cs."Id"
    JOIN "Topics" t ON t."Id" = cst."TopicId"
    WHERE NOT cs."IsDeleted" AND NOT t."IsDeleted"
    ORDER BY cs."EntityId", cst."Order", t."Order"
),
lesson_course AS (           -- курс, к которому относится урок
    SELECT DISTINCT ON (clb."LessonId")
           clb."LessonId" AS lesson_id, c."Id" AS course_id, c."Url"::text AS course_url,
           (COALESCE(c."Cost", 0) > 0 AND NOT clb."IsTrial") AS is_paid
    FROM "CourseLessonBindings" clb
    JOIN "Courses" c ON c."Id" = clb."CourseId"
    WHERE NOT clb."IsDeleted" AND NOT c."IsDeleted"
    ORDER BY clb."LessonId", clb."Order"
)
SELECT 'Articles-' || a."Id"::text AS material_id, a."Title"::text AS title,
       a."Description"::text AS description, tp.topic, 'Articles' AS format,
       false AS is_paid,
       'https://kurs.alfabank.ru/articles/' || a."Url"::text || '/' AS url,
       CAST(NULLIF(REGEXP_REPLACE(a."Duration"::text, '[^0-9]', '', 'g'), '') AS INTEGER) AS duration_min,
       NULL::integer AS popularity
FROM "Articles" a LEFT JOIN topic_of tp ON tp.entity_id = a."Id"
WHERE NOT a."IsDeleted"

UNION ALL
SELECT 'Calculators-' || x."Id"::text, x."Title"::text, x."Description"::text, tp.topic,
       'Calculators', false,
       'https://kurs.alfabank.ru/calculators/' || x."Url"::text || '/',
       NULL::integer, NULL::integer
FROM "Calculators" x LEFT JOIN topic_of tp ON tp.entity_id = x."Id"
WHERE NOT x."IsDeleted"

UNION ALL
SELECT 'Courses-' || c."Id"::text, c."Title"::text, c."Description"::text, tp.topic,
       'Courses', (COALESCE(c."Cost", 0) > 0),
       'https://kurs.alfabank.ru/courses/' || c."Url"::text || '/',
       CAST(NULLIF(REGEXP_REPLACE(c."Duration"::text, '[^0-9]', '', 'g'), '') AS INTEGER),
       (SELECT count(*) FROM "CourseUserBindings" cub WHERE cub."CourseId" = c."Id")
FROM "Courses" c LEFT JOIN topic_of tp ON tp.entity_id = c."Id"
WHERE NOT c."IsDeleted"

UNION ALL
SELECT 'Documents-' || x."Id"::text, x."Title"::text, x."Description"::text, tp.topic,
       'Documents', false,
       'https://kurs.alfabank.ru/documents/' || x."Url"::text || '/',
       NULL::integer, NULL::integer
FROM "Documents" x LEFT JOIN topic_of tp ON tp.entity_id = x."Id"
WHERE NOT x."IsDeleted"

UNION ALL
SELECT 'Glossary-' || x."Id"::text, x."Title"::text, x."Description"::text, tp.topic,
       'Glossary', false,
       'https://kurs.alfabank.ru/vocabulary/' || x."Url"::text || '/',
       CAST(NULLIF(REGEXP_REPLACE(x."Duration"::text, '[^0-9]', '', 'g'), '') AS INTEGER), NULL::integer
FROM "Glossary" x LEFT JOIN topic_of tp ON tp.entity_id = x."Id"
WHERE NOT x."IsDeleted"

UNION ALL
SELECT 'Lessons-' || l."Id"::text, l."Title"::text, l."Description"::text,
       COALESCE(tp.topic, tc.topic), 'Lessons', COALESCE(lc.is_paid, false),
       'https://kurs.alfabank.ru/courses/' || lc.course_url || '/',
       CAST(NULLIF(REGEXP_REPLACE(l."Duration"::text, '[^0-9]', '', 'g'), '') AS INTEGER),
       (SELECT count(*) FROM "CourseUserLessonBindings" culb WHERE culb."LessonId" = l."Id")
FROM "Lessons" l
LEFT JOIN topic_of tp ON tp.entity_id = l."Id"
LEFT JOIN lesson_course lc ON lc.lesson_id = l."Id"
LEFT JOIN topic_of tc ON tc.entity_id = lc.course_id
WHERE NOT l."IsDeleted" AND NOT l."IsGroup"

UNION ALL
SELECT 'Podcasts-' || x."Id"::text, x."Title"::text, x."Description"::text, tp.topic,
       'Podcasts', (COALESCE(x."Cost", 0) > 0),
       'https://kurs.alfabank.ru/podcasts/' || x."Url"::text || '/',
       CAST(NULLIF(REGEXP_REPLACE(x."Duration"::text, '[^0-9]', '', 'g'), '') AS INTEGER), NULL::integer
FROM "Podcasts" x LEFT JOIN topic_of tp ON tp.entity_id = x."Id"
WHERE NOT x."IsDeleted"

UNION ALL
SELECT 'Webinars-' || x."Id"::text, x."Title"::text, x."Description"::text, tp.topic,
       'Webinars', false,
       'https://kurs.alfabank.ru/webinars/' || x."Url"::text || '/',
       CAST(NULLIF(REGEXP_REPLACE(x."Duration"::text, '[^0-9]', '', 'g'), '') AS INTEGER), NULL::integer
FROM "Webinars" x LEFT JOIN topic_of tp ON tp.entity_id = x."Id"
WHERE NOT x."IsDeleted";
