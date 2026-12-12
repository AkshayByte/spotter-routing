import { useQuery } from '@tanstack/react-query';
import { useEffect, useId, useRef, useState } from 'react';
import { fetchGeocode } from '../api/client';
import type { AddressValue, GeocodeSuggestion } from '../types/routing';

interface AddressAutocompleteProps {
  label: string;
  value: AddressValue;
  onChange: (next: AddressValue) => void;
  placeholder?: string;
  error?: string;
  disabled?: boolean;
}

export function AddressAutocomplete({
  label,
  value,
  onChange,
  placeholder,
  error,
  disabled,
}: AddressAutocompleteProps) {
  const inputId = useId();
  const listId = useId();
  const wrapperRef = useRef<HTMLDivElement>(null);
  const [focused, setFocused] = useState(false);
  const [debouncedQuery, setDebouncedQuery] = useState(value.text);
  const [activeIndex, setActiveIndex] = useState(-1);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(value.text);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [value.text]);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target as Node)) {
        setFocused(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const shouldSearch = focused && !value.coords && debouncedQuery.trim().length >= 2;

  const { data: suggestions = [], isFetching } = useQuery({
    queryKey: ['geocode', debouncedQuery.trim()],
    queryFn: ({ signal }) => fetchGeocode(debouncedQuery, signal),
    enabled: shouldSearch,
    staleTime: 5 * 60 * 1000,
  });

  const showDropdown = focused && !value.coords && debouncedQuery.trim().length >= 2 && (suggestions.length > 0 || isFetching);

  const pickSuggestion = (item: GeocodeSuggestion) => {
    onChange({ text: item.place_name, coords: [item.lng, item.lat] });
    setFocused(false);
    setActiveIndex(-1);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (!showDropdown || suggestions.length === 0) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1) % suggestions.length);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
    } else if (e.key === 'Enter' && activeIndex >= 0) {
      e.preventDefault();
      pickSuggestion(suggestions[activeIndex]);
    } else if (e.key === 'Escape') {
      setFocused(false);
    }
  };

  return (
    <div className="field" ref={wrapperRef}>
      <label className="field-label" htmlFor={inputId}>
        {label}
      </label>
      <div className="autocomplete-wrap">
        <input
          id={inputId}
          type="text"
          className={`text-input${error ? ' input-error' : ''}`}
          value={value.text}
          placeholder={placeholder}
          disabled={disabled}
          autoComplete="off"
          role="combobox"
          aria-expanded={showDropdown}
          aria-controls={listId}
          aria-autocomplete="list"
          onFocus={() => setFocused(true)}
          onKeyDown={handleKeyDown}
          onChange={(e) => {
            setActiveIndex(-1);
            onChange({ text: e.target.value, coords: undefined });
          }}
        />
        {showDropdown && (
          <ul id={listId} role="listbox" className="autocomplete-menu">
            {isFetching && suggestions.length === 0 ? (
              <li className="autocomplete-status">Searching locations…</li>
            ) : (
              suggestions.map((item, idx) => (
                <li
                  key={item.id || `${item.lng},${item.lat}`}
                  role="option"
                  aria-selected={idx === activeIndex}
                  className={`autocomplete-item${idx === activeIndex ? ' active' : ''}`}
                  onMouseDown={(e) => {
                    e.preventDefault();
                    pickSuggestion(item);
                  }}
                >
                  {item.place_name}
                </li>
              ))
            )}
          </ul>
        )}
      </div>
      {error && <p className="field-error">{error}</p>}
    </div>
  );
}
