from flask import Blueprint, render_template, redirect, request, url_for, flash
from flask_login import login_required
from app.decorators import role_required
from app import brewmonk
from .models import db, Batch, Recipe, Yeast
from datetime import UTC, datetime, timedelta
from app.models import CalendarEvent
from app.utils import (
    liters_to_gallons,
    gallons_to_liters,
    c_to_f,
    f_to_c,
    get_unit_preference,
)


batches_bp = Blueprint('batches_bp', __name__, url_prefix='/batches')

@batches_bp.route('/')
@login_required
def list_batches():
    from app.home import is_in_progress

    today = datetime.now().date()
    batches = Batch.query.order_by(Batch.start_date.desc()).all()
    in_progress = [b for b in batches if is_in_progress(b, today)]
    done = [b for b in batches if not is_in_progress(b, today) and not b.consumed_date]
    consumed = [b for b in batches if not is_in_progress(b, today) and b.consumed_date]
    main_types = ['Mead', 'Wine', 'Beer', 'Hard Cider']

    return render_template(
        'batches.html',
        in_progress_batches=in_progress,
        mead_batches=[b for b in done if b.alcohol_type == 'Mead'],
        wine_batches=[b for b in done if b.alcohol_type == 'Wine'],
        beer_batches=[b for b in done if b.alcohol_type == 'Beer'],
        cider_batches=[b for b in done if b.alcohol_type == 'Hard Cider'],
        other_batches=[b for b in done if b.alcohol_type not in main_types],
        consumed_batches=consumed,
        now_day=today.isoformat(),
        today=today,
    )

@batches_bp.route('/<int:batch_id>')
@login_required
def view_batch(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    batch_size_liters = gallons_to_liters(batch.batch_size) if batch.batch_size else None
    fermentation_temp_c = None
    try:
        fermentation_temp_c = f_to_c(float(batch.fermentation_temp)) if batch.fermentation_temp is not None else None
    except (TypeError, ValueError):
        fermentation_temp_c = None

    return render_template(
        'batch_detail.html',
        batch=batch,
        now_day=datetime.now().date().isoformat(),
        timedelta=timedelta,
        batch_size_liters=batch_size_liters,
        fermentation_temp_c=fermentation_temp_c,
        unit_preference=get_unit_preference(),
        bm=brewmonk.card(batch),
    )

@batches_bp.route("/<int:batch_id>/consumed", methods=["POST"])
@login_required
@role_required("admin", "editor")
def set_consumed(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    if request.form.get("consumed") != "yes":
        batch.consumed_date = None
    elif batch.end_date and batch.end_date.date() <= datetime.now().date():
        batch.consumed_date = datetime.now().date()
    db.session.commit()
    if request.form.get("back") == "list":
        return redirect(url_for("routes.batches_bp.list_batches"))
    return redirect(url_for("routes.batches_bp.view_batch", batch_id=batch.id))

@batches_bp.route('/<int:batch_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'editor')
def edit_batch(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    recipes = Recipe.query.order_by(Recipe.name).all()
    yeasts = Yeast.query.order_by(Yeast.name).all()
    selected_units = get_unit_preference()

    def _convert_to_display(value):
        if value is None:
            return ''
        try:
            return round(value, 2)
        except (TypeError, ValueError):
            return value

    if request.method == 'POST':
        units = get_unit_preference()
        start_date_raw = (request.form.get('start_date') or '').strip()
        end_date_raw = (request.form.get('end_date') or '').strip()
        try:
            start_date = datetime.strptime(start_date_raw, '%Y-%m-%d')
            end_date = datetime.strptime(end_date_raw, '%Y-%m-%d') if end_date_raw else None
        except ValueError:
            flash('Dates must use the YYYY-MM-DD format.', 'danger')
            return redirect(url_for('routes.batches_bp.edit_batch', batch_id=batch.id))

        batch.name = request.form.get('name')
        batch.recipe_id = request.form.get('recipe_id') or None
        batch.yeast_id = request.form.get('yeast_id') or None
        batch.start_date = start_date
        batch.end_date = end_date
        try:
            input_batch_size = float(request.form.get('batch_size'))
        except (TypeError, ValueError):
            input_batch_size = None
        batch.batch_size = (
            liters_to_gallons(input_batch_size) if units == 'metric' else input_batch_size
        )

        try:
            initial_gravity = round(float(request.form.get('initial_gravity')), 3)
        except (TypeError, ValueError):
            initial_gravity = None

        try:
            final_gravity = round(float(request.form.get('final_gravity')), 3)
        except (TypeError, ValueError):
            final_gravity = None

        if initial_gravity is not None and final_gravity is not None:
            abv = round((initial_gravity - final_gravity) * 131.25, 2)
        else:
            abv = None

        batch.initial_gravity = initial_gravity
        batch.final_gravity = final_gravity
        batch.abv = abv

        try:
            input_ferm_temp = float(request.form.get('fermentation_temp'))
        except (TypeError, ValueError):
            input_ferm_temp = None
        batch.fermentation_temp = (
            c_to_f(input_ferm_temp) if units == 'metric' else input_ferm_temp
        )
        batch.water_type = request.form.get('water_type') or None
        batch.yeast_type = request.form.get('yeast_type') or None
        batch.tosna_enabled = 'enable_tosna' in request.form
        batch.backsweetened = 'backsweetened' in request.form
        batch.pectic_used = 'pectic_used' in request.form
        try:
            batch.priming_sugar_amount = round(float(request.form.get('priming_sugar_amount')), 2)
        except (TypeError, ValueError):
            batch.priming_sugar_amount = None
        batch.priming_sugar_type = request.form.get('priming_sugar_type') or None
        batch.flavor_additions = request.form.get('flavor_additions') or None
        batch.notes = request.form.get('notes') or None

        # Hydrometer settings. Disabled fields are not submitted, so leave things be then.
        settings = brewmonk.get_settings()
        newly_linked = False
        if batch.end_date:
            if settings.brewmonk_batch_id == batch.id:
                brewmonk.unlink(settings)
        elif 'linked' in request.form:
            if request.form['linked'] == 'yes':
                # After the OG field above, so the hydrometer value wins when asked for
                brewmonk.set_first_as_og(batch, request.form.get('use_og') == 'yes')
                if settings.brewmonk_batch_id != batch.id:
                    settings.brewmonk_batch_id = batch.id
                    settings.brewmonk_linked_at = datetime.now()
                    newly_linked = True
            elif settings.brewmonk_batch_id == batch.id:
                brewmonk.unlink(settings)

        db.session.commit()
        flash("Batch updated successfully.", "success")
        if newly_linked:
            flash(f'Hydrometer linked to {batch.name}. ' + brewmonk.sync(), 'success')
        return redirect(url_for('routes.batches_bp.view_batch', batch_id=batch.id))

    display_batch_size = _convert_to_display(
        gallons_to_liters(batch.batch_size) if selected_units == 'metric' else batch.batch_size
    )
    try:
        fermentation_temp_display = _convert_to_display(
            f_to_c(float(batch.fermentation_temp)) if selected_units == 'metric' else batch.fermentation_temp
        )
    except (TypeError, ValueError):
        fermentation_temp_display = batch.fermentation_temp or ''

    return render_template(
        'edit_batch.html',
        bm=brewmonk.card(batch),
        batch=batch,
        recipes=recipes,
        yeasts=yeasts,
        unit_preference=selected_units,
        display_batch_size=display_batch_size,
        fermentation_temp_display=fermentation_temp_display,
    )
    
@batches_bp.route('/<int:batch_id>/delete', methods=['POST'])
@login_required
@role_required('admin')
def delete_batch(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    db.session.delete(batch)
    db.session.commit()
    flash(f"Batch '{batch.name}' deleted successfully.", "success")
    return redirect(url_for('routes.batches_bp.list_batches'))

@batches_bp.route('/new', methods=['GET', 'POST'])
@login_required
@role_required('admin', 'editor')
def new_batch():
    recipes = Recipe.query.order_by(Recipe.name).all()
    yeasts = Yeast.query.order_by(Yeast.name).all()
    show_warning = len(recipes) == 0

    if request.method == 'POST':
        units = get_unit_preference()
        recipe_id_raw = request.form.get('recipe_id')
        name = request.form.get('name', '').strip()
        start_date_raw = request.form.get('start_date', '').strip()
        tosna_total = None
        tosna_per_day = None
        tosna_enabled = 'enable_tosna' in request.form

        try:
            recipe_id = int(recipe_id_raw)
            recipe = db.session.get(Recipe, recipe_id)
            if not recipe:
                raise ValueError("Recipe not found.")
        except (TypeError, ValueError):
            flash("A valid recipe must be selected.", "danger")
            return redirect(url_for('routes.batches_bp.new_batch'))

        if not name:
            flash("Batch name is required.", "danger")
            return redirect(url_for('routes.batches_bp.new_batch'))

        if not start_date_raw:
            flash("Start date is required.", "danger")
            return redirect(url_for('routes.batches_bp.new_batch'))

        try:
            start_date = datetime.strptime(start_date_raw, '%Y-%m-%d')
        except ValueError:
            flash("Invalid start date format.", "danger")
            return redirect(url_for('routes.batches_bp.new_batch'))

        try:
            initial_gravity = round(float(request.form.get('initial_gravity')), 3)
        except (TypeError, ValueError):
            initial_gravity = None

        try:
            final_gravity = round(float(request.form.get('final_gravity')), 3)
        except (TypeError, ValueError):
            final_gravity = None

        try:
            input_batch_size = float(request.form.get('batch_size'))
        except (TypeError, ValueError):
            input_batch_size = None

        batch_size = (
            liters_to_gallons(input_batch_size) if units == 'metric' else input_batch_size
        )

        if initial_gravity and final_gravity:
            abv = round((initial_gravity - final_gravity) * 131.25, 2)
        else:
            abv = None

        try:
            input_ferm_temp = float(request.form.get('fermentation_temp'))
        except (TypeError, ValueError):
            input_ferm_temp = None

        fermentation_temp = (
            c_to_f(input_ferm_temp) if units == 'metric' else input_ferm_temp
        )

        if tosna_enabled and batch_size and initial_gravity and initial_gravity >= 1.050:
            must_liters = gallons_to_liters(batch_size)
            tosna_total = round(0.8 * must_liters, 2)
            tosna_per_day = round(tosna_total / 4, 2)
        elif tosna_enabled:
            flash("Could not calculate TOSNA due to missing or invalid values.", "warning")
            tosna_enabled = False

        try:
            priming_sugar_amount = round(float(request.form.get('priming_sugar_amount')), 2)
        except (TypeError, ValueError):
            priming_sugar_amount = None
        priming_sugar_type = request.form.get('priming_sugar_type') or None

        batch = Batch(
            name=name,
            recipe_id=recipe_id,
            start_date=start_date,
            alcohol_type=recipe.alcohol_type,
            yeast_id=request.form.get('yeast_id') or None,
            tosna_enabled=tosna_enabled,
            tosna_total=tosna_total,
            tosna_per_day=tosna_per_day,
            initial_gravity=initial_gravity,
            final_gravity=final_gravity,
            abv=abv,
            batch_size=batch_size,
            fermentation_temp=fermentation_temp,
            water_type=request.form.get('water_type') or None,
            yeast_type=request.form.get('yeast_type') or None,
            backsweetened='backsweetened' in request.form,
            pectic_used='pectic_used' in request.form,
            priming_sugar_amount=priming_sugar_amount,
            priming_sugar_type=priming_sugar_type,
            flavor_additions=request.form.get('flavor_additions') or None,
            notes=request.form.get('notes') or None
        )

        db.session.add(batch)
        db.session.commit()
        flash("Batch created successfully.", "success")
        return redirect(url_for('routes.batches_bp.list_batches'))

    return render_template(
        'new_batch.html',
        recipes=recipes,
        yeasts=yeasts,
        show_warning=show_warning,
        unit_preference=get_unit_preference(),
    )
    
### Calculator additions ###

@batches_bp.route('/batch/<int:batch_id>/tosna', methods=['POST'])
@login_required
@role_required('admin', 'editor')
def calculate_tosna(batch_id):
    batch = db.get_or_404(Batch, batch_id)

    if not batch.initial_gravity or not batch.batch_size:
        flash("Missing gravity or batch size — cannot calculate TOSNA.", "warning")
        return redirect(url_for('routes.batches_bp.view_batch', batch_id=batch.id))

    if batch.initial_gravity < 1.050:
        flash("OG too low for TOSNA.", "warning")
        return redirect(url_for('routes.batches_bp.view_batch', batch_id=batch.id))

    # Calculate TOSNA
    must_liters = gallons_to_liters(batch.batch_size)
    total = round(0.8 * must_liters, 2)
    per_day = round(total / 4, 2)

    # Add to calendar if requested
    if 'add_to_calendar' in request.form:
        base_date = batch.start_date.date() if batch.start_date else datetime.now(UTC).date()
        for i in range(4):
            event = CalendarEvent(
                title=f"TOSNA Day {i + 1}",
                start=base_date + timedelta(days=i),
                note=f"Add {per_day}g Fermaid O for batch {batch.name}",
                batch_id=batch.id
            )
            db.session.add(event)
        db.session.commit()
        flash("TOSNA schedule added to calendar.", "success")
    else:
        flash(f"TOSNA calculated: {total}g total / {per_day}g per day.", "success")

    return redirect(url_for('routes.batches_bp.view_batch', batch_id=batch.id))
    
### Calendar additions ###

@batches_bp.route('/batch/<int:batch_id>/add-tosna-calendar', methods=['POST'])
@login_required
@role_required('admin', 'editor')
def add_tosna_to_calendar(batch_id):
    batch = db.get_or_404(Batch, batch_id)
    if not batch.tosna_enabled or not batch.start_date:
        flash("TOSNA schedule not available for this batch.", "warning")
        return redirect(url_for('routes.batches_bp.view_batch', batch_id=batch.id))

    base_date = batch.start_date.date()
    for i in range(4):
        event = CalendarEvent(
            title=f"TOSNA Day {i + 1}",
            start=base_date + timedelta(days=i),
            note=f"Add {batch.tosna_per_day}g Fermaid O to {batch.name}",
            batch_id=batch.id
        )
        db.session.add(event)

    db.session.commit()
    flash("TOSNA schedule added to calendar.", "success")
    return redirect(url_for('routes.batches_bp.view_batch', batch_id=batch.id))
