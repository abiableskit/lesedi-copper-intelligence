{# Generic test: fails for any row where the column is not strictly positive. #}
{% test is_positive(model, column_name) %}
select * from {{ model }} where {{ column_name }} <= 0
{% endtest %}

{# Generic test: fails for any row where the column is outside [min_value, max_value]. #}
{% test between(model, column_name, min_value, max_value) %}
select * from {{ model }} where {{ column_name }} < {{ min_value }} or {{ column_name }} > {{ max_value }}
{% endtest %}

{# Generic model test: each truck appears at most once per day. #}
{% test unique_truck_day(model) %}
select truck_id, date, count(*) from {{ model }} group by 1, 2 having count(*) > 1
{% endtest %}
