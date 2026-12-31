from django.apps import apps
from django.db.models import Q, Value, F, Field
from django.db.models.functions import Concat
from django.db.models.fields import CharField
from django.shortcuts import render
from django.views.decorators.http import require_GET
from django.urls import NoReverseMatch, reverse

from core.decorators import spielleitung_only, verified_account
from quiz.models import SpielerModule, RelQuiz, Subject
from quiz.views import get_grade_score

from .forms import GlobalSearchForm, all_subclasses

# dice roll
@require_GET
@verified_account
def random(request):
    dice = [
        {"art": "W4", "faces": [i for i in range(1, 5)]},
        {"art": "W6", "faces": [i for i in range(1, 7)]},
        {"art": "W8", "faces": [i for i in range(1, 9)]},
        {"art": "W10", "faces": [i for i in range(1, 11)]},
        {"art": "W12", "faces": [i for i in range(1, 13)]},
        {"art": "W20", "faces": [i for i in range(1, 21)]},
        {"art": "W100", "faces": [i for i in range(1, 101)]}
    ]

    return render(request, 'service/random.html', {'topic': 'Würfel', "dice": dice})


# quiz big brother
@require_GET
@verified_account
@spielleitung_only("quiz:index")
def quiz_BB(request):

    table = [[{"text": "Name"}, {"text": "Punkte"}, {"text": "Gesamt"}, *[{"text": s.titel} for s in Subject.objects.all().order_by("titel")]]]

    all_spieler = RelQuiz.objects.prefetch_related("spieler").order_by("-quiz_points_achieved")
    for rel in all_spieler:
        # get name and points
        row = [
            {"text": rel.spieler.__str__(), "link": reverse('service:quizTimetable', args=[rel.spieler.id])},
            {"text": rel.quiz_points_achieved}, {}
        ]

        # use questions of seen/passed modules
        sp_mo_qs = SpielerModule.objects\
            .prefetch_related("spielersession_set__questions__question__topic__subject")\
            .filter(spieler=rel.spieler).exclude(achieved_points=None)
        sp_mods = [sp_mo for sp_mo in sp_mo_qs if sp_mo.pointsEarned()]      # state=passed OR seen
        sessions = [sp_mo.getFinishedSession() for sp_mo in sp_mods if sp_mo is not None]

        # really retrieve (spieler)questions
        passed_sp_qs = []
        for s in sessions:
            if s is None: continue      # ignore, can happen, e.g. on a passed module with deleted sessions

            passed_sp_qs += s.questions.all()

        # collect noten from all subjects (table[0][3:]) row and average
        sum_max_points = 0
        sum_achieved_points = 0

        for s in table[0][3:]:

            subject = s["text"]

            # get achieved points & delete all questions of current subject from list (speed)
            max_points = 0
            achieved_points = 0

            reduced_questions = []
            for sp_q in passed_sp_qs:

                # take question over to next subject
                if sp_q.question.topic.subject.titel != subject:
                    reduced_questions.append(sp_q)
                    continue

                # TODO don't just ignore a value of null on a finished session question!
                if sp_q.achieved_points is None: continue

                # get achieved points (sum points of questions whose modules are at least open)
                achieved_points += sp_q.achieved_points

                # get max points (sum points of questions whose modules are at least open)
                max_points += sp_q.question.points

            passed_sp_qs = reduced_questions

            grade_score, tag_class = get_grade_score(achieved_points, max_points)

            # collect vals for cell and append it to player's row
            cell = {"grade_score": grade_score, "tag_class": tag_class, "section_done": achieved_points == max_points,
                            "text": "{}/{}".format(round(achieved_points, 2), round(max_points, 2))}
            row.append(cell)

            # for average
            sum_max_points += max_points
            sum_achieved_points += achieved_points

        # construct entry for average
        grade_score, tag_class = get_grade_score(sum_achieved_points, sum_max_points)
        row[2] = {"grade_score": grade_score, "tag_class": tag_class, "section_done": sum_achieved_points == sum_max_points,
                  "text": "{}/{}".format(round(sum_achieved_points, 2), round(sum_max_points, 2))}

        # add row containing one player to table
        table.append(row)

    context = {
        "table": table,
        "topic": "Big Brother nach Punkten",
        "app_index": "Quiz",
        "app_index_url": reverse("quiz:sp_index")
    }

    return render(request, "service/quiz_BB.html", context)


@verified_account
@spielleitung_only("base:index")
def global_search(request):

    form = None
    initial = {
        "exclude_models": ["log:log", "admin:logentry", "auth:permission", "contenttypes:contenttype", "logRequest:request", "sessions:session", "push_notifications:webpushdevice", "changelog:changelog", "httpChat:message", "cards:transaction"],
        "field_types": ["CharField", "TextField"],
    }
    results = {}
    
    if request.method == "GET": form = GlobalSearchForm(initial=initial)
    else:
        form = GlobalSearchForm(request.POST, initial=initial)
        form.full_clean()
        if form.is_valid():
            SEARCH_TERM = form.cleaned_data["search_term"]
            FIELDS = tuple([f for f in all_subclasses(Field) if f.__name__ in form.cleaned_data["field_types"]])
            EXCLUDE_MODELS = form.cleaned_data["exclude_models"]

            # go over all models and print the result
            for config_name, Model in [(config_name, Model) for config_name, info in apps.app_configs.items() for Model in apps.get_app_config(config_name).get_models() if info.models and f"{config_name}:{Model._meta.model_name}" not in EXCLUDE_MODELS]:
                # get names of all fields fitting the description
                fields = [
                    field.name
                    for field in Model._meta.get_fields()
                    if (
                        field.concrete
                        and not field.many_to_many
                        and not field.one_to_many
                        and isinstance(field, FIELDS)
                    )
                ]
                if not fields: continue

                # get qs
                filter = Q()
                for field_name in fields: filter |= Q(**{f"{field_name}__contains": SEARCH_TERM})

                result = None
                try:
                    admin_url = reverse(
                        f"admin:{config_name}_{Model._meta.model_name}_change",  
                        args=[1],
                    ).split("1")

                    result = Model.objects.filter(filter).annotate(
                        admin_url = Concat(Value(admin_url[0]), F("pk"), Value(admin_url[1]), output_field=CharField()),
                    )
                except NoReverseMatch:
                    result = Model.objects.filter(filter)

                # get results
                if result:
                    results[f"{config_name}:{Model._meta.model_name}"] = (result, fields)


    context = {
        "topic": "Globale Suche",
        "app_index": "Admin",
        "app_index_url": reverse("admin:index"),

        "form": form,
        "results": results,
    }
    return render(request, "service/global_search.html", context)